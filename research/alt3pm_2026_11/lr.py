import numpy as np, pandas as pd
class Fit:
    pass
def logit_fit(y, X, w=None, l2=0.0):
    """IRLS logistic regression; X DataFrame (const added). Returns object with params, bse, pvalues, predict."""
    from scipy.stats import norm
    Xv = np.column_stack([np.ones(len(X)), X.to_numpy(float)]); y = np.asarray(y, float)
    w = np.ones(len(y)) if w is None else np.asarray(w, float)
    b = np.zeros(Xv.shape[1])
    for _ in range(50):
        p = 1 / (1 + np.exp(-Xv @ b)); W = w * p * (1 - p)
        H = Xv.T @ (Xv * W[:, None]) + l2 * np.eye(len(b)); g = Xv.T @ (w * (y - p)) - l2 * b
        step = np.linalg.solve(H, g); b += step
        if np.abs(step).max() < 1e-9: break
    f = Fit(); names = ["const", *X.columns]
    f.params = pd.Series(b, names); f.bse = pd.Series(np.sqrt(np.diag(np.linalg.inv(H))), names)
    f.pvalues = pd.Series(2 * (1 - norm.cdf(np.abs(b / f.bse))), names)
    f.predict = lambda Z: 1 / (1 + np.exp(-(np.column_stack([np.ones(len(Z)), Z.to_numpy(float)]) @ b)))
    return f
def ols(y, X):
    Xv = np.column_stack([np.ones(len(X)), X.to_numpy(float)]); y = np.asarray(y, float)
    b, *_ = np.linalg.lstsq(Xv, y, rcond=None); r = y - Xv @ b
    s2 = r @ r / (len(y) - len(b)); se = np.sqrt(np.diag(s2 * np.linalg.inv(Xv.T @ Xv)))
    return pd.Series(b, ["const", *X.columns]), pd.Series(b / se, ["const", *X.columns]), 1 - r.var() / y.var()
