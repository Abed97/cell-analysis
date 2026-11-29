"""PIP-FUCCI phase calling.

G1: PIP-mVenus (green) high, Geminin-mCherry (red) low.
S:  green degraded at S entry, red accumulating -> red only / very low green.
G2/M: green re-accumulates while red stays high -> both high.
Raw calls come from two gates on a red-vs-green scatter. Smoothing then enforces the order
G1 -> S -> G2/M within a track (a Viterbi pass), so cells do not flicker between phases.
"""

from __future__ import annotations

import numpy as np

PHASES = ["G1", "S", "G2M"]
RAW = ["G1", "S", "G2M", "DIM"]
CODE = {"G1": 0, "S": 1, "G2M": 2, "DIM": 3}


def normalise(red: np.ndarray, green: np.ndarray) -> tuple[np.ndarray, np.ndarray, dict]:
    def scale(v):
        v = np.asarray(v, dtype=np.float64)
        v = v[np.isfinite(v)]
        s = np.percentile(v, 99) if v.size else 1.0
        return float(s) if s > 0 else 1.0

    sr, sg = scale(red), scale(green)
    r = np.clip(np.nan_to_num(np.asarray(red, dtype=np.float64)) / sr, 0, None)
    g = np.clip(np.nan_to_num(np.asarray(green, dtype=np.float64)) / sg, 0, None)
    return r.astype(np.float32), g.astype(np.float32), {"red": sr, "green": sg}


def auto_gate(values: np.ndarray, floor: float | None = None) -> float:
    from skimage.filters import threshold_otsu

    v = np.asarray(values, dtype=np.float64)
    v = v[np.isfinite(v)]
    v = np.clip(v, 0, 1.5)
    if v.size < 10:
        t = 0.35
    else:
        try:
            # sqrt spreads the dim end where the transitions sit
            t = float(threshold_otsu(np.sqrt(v))) ** 2
        except Exception:
            t = 0.35
    t = float(min(max(t, 0.05), 0.9))
    if floor is not None and np.isfinite(floor):
        t = max(t, float(floor) * 1.1)
    return t


def raw_calls(r: np.ndarray, g: np.ndarray, gate_red: float, gate_green: float) -> np.ndarray:
    hi_g = g >= gate_green
    hi_r = r >= gate_red
    out = np.full(r.shape, 3, dtype=np.int8)
    out[hi_g & ~hi_r] = 0
    out[~hi_g & hi_r] = 1
    out[hi_g & hi_r] = 2
    return out


def emissions(r, g, gate_red, gate_green, k: float = 6.0) -> np.ndarray:
    """Soft membership of each observation in G1 / S / G2M (n, 3)."""
    x = np.asarray(g, dtype=np.float64) / gate_green
    y = np.asarray(r, dtype=np.float64) / gate_red
    hg = 1.0 / (1.0 + np.exp(-k * np.log(np.clip(x, 1e-3, None)) * 2))
    hr = 1.0 / (1.0 + np.exp(-k * np.log(np.clip(y, 1e-3, None)) * 2))
    pg1 = hg * (1 - hr)
    ps = (1 - hg) * hr
    pg2 = hg * hr
    pdim = (1 - hg) * (1 - hr)
    e = np.stack([pg1 + 0.5 * pdim, ps + 0.45 * pdim, pg2 + 0.05 * pdim], axis=-1) + 1e-3
    return e / e.sum(axis=-1, keepdims=True)


def smooth_tracks(track_index: np.ndarray, frame: np.ndarray, emis: np.ndarray, interval_h: float,
                  window: int = 1) -> np.ndarray:
    """Viterbi per track with order constraints. Returns smoothed state (0,1,2) per detection.

    track_index: dense 0..T-1 track index per detection; frames sorted within a track.
    """
    n = len(track_index)
    out = np.zeros(n, dtype=np.int8)
    if n == 0:
        return out
    order = np.lexsort((frame, track_index))
    ti = track_index[order]
    T = int(ti.max()) + 1
    counts = np.bincount(ti, minlength=T)
    L = int(counts.max())
    starts = np.concatenate([[0], np.cumsum(counts)[:-1]])
    pos = np.arange(n) - starts[ti]
    E = np.ones((T, L, 3))  # neutral beyond track end
    E[ti, pos] = emis[order]
    valid = np.zeros((T, L), bool)
    valid[ti, pos] = True

    if window > 1:
        # average soft memberships over a window (in frames) within each track
        k = np.ones(window) / window
        from scipy.ndimage import convolve1d

        num = convolve1d(np.where(valid[..., None], E, 0.0), k, axis=1, mode="constant")
        den = convolve1d(valid.astype(float), k, axis=1, mode="constant")[..., None]
        E = np.where(valid[..., None], num / np.clip(den, 1e-9, None), 1.0)

    # transition probabilities per frame from typical phase lengths (hours)
    dwell = np.array([10.0, 8.0, 5.0])
    p_leave = 1 - np.exp(-interval_h / dwell)
    A = np.full((3, 3), 1e-9)
    A[0, 0], A[0, 1] = 1 - p_leave[0], p_leave[0]
    A[1, 1], A[1, 2] = 1 - p_leave[1], p_leave[1]
    A[2, 2] = 1 - p_leave[2]
    A[2, 0] = p_leave[2] * 0.2  # a missed division inside one track
    A[0, 2] = 1e-6  # skipping S entirely is very unlikely
    logA = np.log(A / A.sum(axis=1, keepdims=True))
    logE = np.log(E)
    prior = np.log(np.array([0.5, 0.3, 0.2]))

    delta = prior + logE[:, 0]
    back = np.zeros((T, L, 3), dtype=np.int8)
    eye = np.where(np.eye(3) > 0, 0.0, -1e9)
    for t in range(1, L):
        cand = delta[:, :, None] + np.where(valid[:, t, None, None], logA[None], eye[None])
        back[:, t] = np.argmax(cand, axis=1)
        delta = np.max(cand, axis=1) + np.where(valid[:, t, None], logE[:, t], 0.0)
    states = np.zeros((T, L), dtype=np.int8)
    states[:, L - 1] = np.argmax(delta, axis=1)
    for t in range(L - 1, 0, -1):
        states[:, t - 1] = back[np.arange(T), t, states[:, t]]
    out[order] = states[ti, pos]
    return out


# ------------------------------------------------------------ clusters (machine learning)
# A Gaussian mixture with four groups (G1, S, G2/M, dim) fitted to every nucleus of the experiment
# on sqrt(green) vs sqrt(red), where the groups are rounder than on the raw scale. The groups start
# from the gate quadrants and are held near them by a weak prior (MAP-EM), so G2/M keeps its place
# even when few cells are in G2/M; a fit whose groups end up in the wrong order is rejected.
# The dim group is not free: dim means both reporters are off, so it sits at the green of S cells
# (green off) and the red of G1 cells (red off), with their spreads. A free dim group grows into a
# catch-all between the others and takes cells at the G1/S switch that are clearly on their way.
GMM_K = 4
GMM_TEMPER = 0.5  # flatter probabilities for the track smoothing, so it can still overrule a noisy frame


def gmm_features(r, g) -> np.ndarray:
    r = np.clip(np.nan_to_num(np.asarray(r, np.float64)), 0, 1.5)
    g = np.clip(np.nan_to_num(np.asarray(g, np.float64)), 0, 1.5)
    return np.stack([np.sqrt(g), np.sqrt(r)], axis=-1)


def _log_gauss(X, mu, cov):
    d = X - mu
    try:
        L = np.linalg.cholesky(cov)
    except np.linalg.LinAlgError:
        L = np.linalg.cholesky(cov + np.eye(2) * 1e-4)
    z = np.linalg.solve(L, d.T)
    return -0.5 * (z * z).sum(0) - np.log(np.diag(L)).sum() - np.log(2 * np.pi)


def _log_joint(X, model, temper: float = 1.0):
    w = np.asarray(model["weights"], np.float64)
    mus, covs = np.asarray(model["means"], np.float64), np.asarray(model["covs"], np.float64)
    return np.stack([temper * (np.log(w[k]) + _log_gauss(X, mus[k], covs[k])) for k in range(GMM_K)], axis=-1)


def gmm_posteriors(model: dict, r, g, temper: float = 1.0) -> np.ndarray:
    """Probability of each group (G1, S, G2/M, dim) per nucleus, (n, 4)."""
    lj = _log_joint(gmm_features(r, g), model, temper)
    lj -= lj.max(axis=1, keepdims=True)
    p = np.exp(lj)
    return p / p.sum(axis=1, keepdims=True)


def gmm_calls(model: dict, r, g) -> np.ndarray:
    return np.argmax(gmm_posteriors(model, r, g), axis=1).astype(np.int8)


def gmm_emissions(model: dict, r, g) -> np.ndarray:
    """As emissions(), from the groups' probabilities: soft membership of G1 / S / G2M (n, 3)."""
    p = gmm_posteriors(model, r, g, GMM_TEMPER)
    e = np.stack([p[:, 0] + 0.5 * p[:, 3], p[:, 1] + 0.45 * p[:, 3], p[:, 2] + 0.05 * p[:, 3]], axis=-1) + 1e-3
    return e / e.sum(axis=-1, keepdims=True)


def gmm_check(model: dict) -> str | None:
    """None if the groups sit where PIP-FUCCI puts them, else what is wrong."""
    m = np.asarray(model["means"])  # columns: sqrt(green), sqrt(red)
    g1, s, g2, dim = m
    rules = [(g1[0] > s[0] and g1[0] > dim[0], "G1 is not the greenest group"),
             (s[1] > g1[1] and s[1] > dim[1], "S is not redder than G1 and dim"),
             (g2[0] > s[0] and g2[1] > g1[1], "G2/M is not both green and red"),
             (dim[0] < g1[0] and dim[1] < s[1], "the dim group is not dim")]
    bad = [msg for ok, msg in rules if not ok]
    return "; ".join(bad) or None


def fit_gmm(r, g, gate_red: float, gate_green: float, max_n: int = 40000, iters: int = 300,
            seed: int = 0) -> tuple[dict | None, str]:
    """Fit the four groups to these nuclei. Returns (model, note); model is None when the fit is not
    usable (too few nuclei, or groups in the wrong place), and the gates are used instead."""
    X = gmm_features(r, g)
    X = X[np.isfinite(X).all(axis=1)]
    if len(X) < 200:
        return None, f"only {len(X)} nuclei, too few to fit groups"
    rng = np.random.default_rng(seed)
    if len(X) > max_n:
        X = X[rng.choice(len(X), max_n, replace=False)]
    n = len(X)
    # start: the gate quadrants
    a, b = np.sqrt(max(gate_green, 1e-3)), np.sqrt(max(gate_red, 1e-3))
    lab = raw_calls(X[:, 1] ** 2, X[:, 0] ** 2, gate_red, gate_green)
    anchors = np.array([[a + 0.25, b * 0.6], [a * 0.6, b + 0.25], [a + 0.25, b + 0.25], [a * 0.6, b * 0.6]])
    mu0 = np.zeros((GMM_K, 2))
    cov0 = np.zeros((GMM_K, 2, 2))
    w = np.zeros(GMM_K)
    for k in range(GMM_K):
        xk = X[lab == k]
        if len(xk) >= 10:
            mu0[k] = xk.mean(0)
            cov0[k] = np.cov(xk.T) + np.eye(2) * 1e-4
        else:
            mu0[k] = anchors[k]
            cov0[k] = np.eye(2) * 0.004
        w[k] = max(len(xk) / n, 0.01)
    w /= w.sum()
    prior_cov = np.eye(2) * 0.003
    kappa = max(20.0, 0.002 * n)  # the prior weighs as much as this many nuclei
    mus, covs = mu0.copy(), cov0.copy()
    prev = -np.inf
    for _ in range(iters):
        lj = _log_joint(X, {"weights": w, "means": mus, "covs": covs})
        mx = lj.max(axis=1, keepdims=True)
        ll = float((mx[:, 0] + np.log(np.exp(lj - mx).sum(1))).mean())
        resp = np.exp(lj - mx)
        resp /= resp.sum(axis=1, keepdims=True)
        nk = resp.sum(0)
        w = np.maximum(nk / n, 1e-3)
        w /= w.sum()
        for k in range(GMM_K - 1):
            mus[k] = (resp[:, k] @ X + kappa * mu0[k]) / (nk[k] + kappa)
            d = X - mus[k]
            covs[k] = ((resp[:, k, None] * d).T @ d + kappa * prior_cov) / (nk[k] + kappa) + np.eye(2) * 1e-5
        mus[3] = [mus[1][0], mus[0][1]]  # dim: green as in S, red as in G1
        covs[3] = np.diag([covs[1][0, 0], covs[0][1, 1]])
        if ll - prev < 1e-7:
            break
        prev = ll
    model = {"space": "sqrt", "means": mus.round(6).tolist(), "covs": covs.round(8).tolist(),
             "weights": w.round(6).tolist(), "n": int(n), "loglik": round(prev, 5)}
    bad = gmm_check(model)
    if bad:
        return None, f"the groups did not separate as expected ({bad})"
    return model, f"fitted to {n:,} nuclei"


def gmm_valid(model) -> bool:
    try:
        m, c, w = (np.asarray(model[k], np.float64) for k in ("means", "covs", "weights"))
        return (m.shape == (GMM_K, 2) and c.shape == (GMM_K, 2, 2) and w.shape == (GMM_K,)
                and np.isfinite(m).all() and np.isfinite(c).all() and (w > 0).all()
                and all(np.linalg.eigvalsh(ck).min() > 0 for ck in c))
    except Exception:
        return False


def gmm_regions(model: dict, dom: float = 1.2, n: int = 72) -> list:
    """The winning group on an n x n grid over [0, dom] (green across, red up; rows from the bottom)."""
    v = (np.arange(n) + 0.5) / n * dom
    gg, rr = np.meshgrid(v, v)
    return gmm_calls(model, rr.ravel(), gg.ravel()).tolist()


def gmm_ellipses(model: dict, sd: float = 2.4477, pts: int = 48) -> list:
    """Each group's 95% outline (2.45 SD in 2-D), back on the normalised scale: [[[green, red], ...] x 4]."""
    out = []
    t = np.linspace(0, 2 * np.pi, pts)
    circle = np.stack([np.cos(t), np.sin(t)])
    for mu, cov in zip(np.asarray(model["means"]), np.asarray(model["covs"])):
        L = np.linalg.cholesky(cov)
        xy = np.clip(mu[:, None] + sd * L @ circle, 0, None) ** 2
        out.append([[round(float(a), 4), round(float(b), 4)] for a, b in xy.T])
    return out
