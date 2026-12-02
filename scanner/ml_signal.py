"""ML confidence layer — calibrated probability, honestly validated.

What this is: a small tabular classifier (logistic baseline + gradient boosting,
ensembled) that outputs a CALIBRATED probability that the next move is up, with a
confidence read. It is NOT a crystal ball — realistic daily-direction accuracy is
~52–55%. Its only job is to tell the sizing layer how much to trust a signal.

What this is NOT: no deep nets (750 daily rows can't fit them — they just learn to
echo yesterday's price), no RL agent sizing real money. Both are documented
overfit traps. See the research notes in the PR description.

Validation is walk-forward with an embargo gap so a label's forward horizon never
overlaps the training window (prevents the autocorrelation leak that plain K-fold
causes on time series).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from scanner.features import FEATURE_COLS


def _make_models():
    """The two base learners. Logistic = hard-to-overfit calibrated baseline;
    gradient boosting = non-linear interactions on tabular data, trains in <1s."""
    logit = make_pipeline(
        StandardScaler(),
        LogisticRegression(C=0.5, max_iter=1000, class_weight="balanced"),
    )
    gbm = HistGradientBoostingClassifier(
        max_depth=3, max_iter=200, learning_rate=0.05,
        l2_regularization=1.0, min_samples_leaf=20, random_state=42,
    )
    return {"logit": logit, "gbm": gbm}


def _fit_calibrated(model, X, y, cv=3):
    """Calibrate probabilities with internal CV. Uses Platt/sigmoid scaling: with
    only ~1000 daily rows, isotonic calibration overfits and produces
    overconfident extremes (verified in the walk-forward backtest). Sigmoid is the
    robust small-data default. Falls back to a plain fit if a class is too small."""
    classes, counts = np.unique(y, return_counts=True)
    if len(classes) < 2 or counts.min() < cv + 1:
        model.fit(X, y)
        return model, False
    method = "isotonic" if counts.min() >= 1500 else "sigmoid"
    cal = CalibratedClassifierCV(model, method=method, cv=cv)
    cal.fit(X, y)
    return cal, True


def _ensemble_proba(models, X):
    ps = [m.predict_proba(X)[:, 1] for m in models.values()]
    return np.mean(ps, axis=0), {k: m.predict_proba(X)[:, 1] for k, m in models.items()}


def walk_forward_eval(feat: pd.DataFrame, labels: pd.Series, *,
                      min_train: int = 252, step: int = 21, embargo: int = 5) -> dict:
    """Expanding-window walk-forward out-of-sample evaluation.

    Train on [0, t), embargo `embargo` rows, test on [t+embargo, t+embargo+step).
    Only out-of-sample predictions are scored — the honest number. Returns OOS
    accuracy, AUC, Brier, a reliability table, and the per-day OOS predictions.
    """
    df = feat.join(labels, how="inner").dropna(subset=["label"])
    X_all = df[FEATURE_COLS].to_numpy()
    y_all = df["label"].astype(int).to_numpy()
    idx = df.index
    n = len(df)
    if n < min_train + embargo + step:
        return {"ok": False, "reason": f"not enough rows ({n}) for walk-forward"}

    oos_p, oos_y, oos_dates = [], [], []
    t = min_train
    while t + embargo < n:
        tr_end = t
        te_start = t + embargo
        te_end = min(te_start + step, n)
        Xtr, ytr = X_all[:tr_end], y_all[:tr_end]
        Xte, yte = X_all[te_start:te_end], y_all[te_start:te_end]
        if len(np.unique(ytr)) < 2 or len(Xte) == 0:
            t += step
            continue
        models = _make_models()
        fitted = {}
        for name, mdl in models.items():
            cal, _ = _fit_calibrated(mdl, Xtr, ytr)
            fitted[name] = cal
        p, _ = _ensemble_proba(fitted, Xte)
        oos_p.extend(p.tolist())
        oos_y.extend(yte.tolist())
        oos_dates.extend([d.isoformat() for d in idx[te_start:te_end]])
        t += step

    if not oos_p:
        return {"ok": False, "reason": "no OOS predictions produced"}

    p = np.array(oos_p)
    y = np.array(oos_y)
    pred = (p >= 0.5).astype(int)
    acc = float((pred == y).mean())
    try:
        auc = float(roc_auc_score(y, p)) if len(np.unique(y)) > 1 else None
    except ValueError:
        auc = None
    brier = float(brier_score_loss(y, p)) if len(np.unique(y)) > 1 else None
    base_rate = float(y.mean())

    # Reliability: bucket predicted prob, compare to realized hit rate
    bins = [0.0, 0.4, 0.45, 0.5, 0.55, 0.6, 1.01]
    reliability = []
    for lo, hi in zip(bins, bins[1:]):
        m = (p >= lo) & (p < hi)
        if m.sum() >= 5:
            reliability.append({
                "bucket": f"{lo:.2f}–{hi:.2f}", "n": int(m.sum()),
                "pred_mean": round(float(p[m].mean()), 3),
                "realized_up": round(float(y[m].mean()), 3),
            })

    return {
        "ok": True, "n_oos": len(p),
        "accuracy": round(acc, 4), "auc": round(auc, 4) if auc is not None else None,
        "brier": round(brier, 4) if brier is not None else None,
        "base_rate_up": round(base_rate, 4),
        "edge_vs_coinflip": round(acc - 0.5, 4),
        "edge_vs_base_rate": round(acc - max(base_rate, 1 - base_rate), 4),
        "reliability": reliability,
        "oos": [{"date": d, "p": round(float(pp), 4), "y": int(yy)}
                for d, pp, yy in zip(oos_dates, oos_p, oos_y)],
    }


def train_and_predict_latest(feat: pd.DataFrame, labels: pd.Series, *, min_train: int = 252) -> dict:
    """Train on all labelled history, predict the latest (unlabelled) row.

    Returns a calibrated P(up over the label horizon), per-model probabilities (so
    disagreement = uncertainty), and a plain-English confidence read. Never a
    'will go up' claim — always a probability with its honest ceiling noted.
    """
    df = feat.join(labels, how="left")
    train = df.dropna(subset=["label"])
    if len(train) < min_train:
        return {"ok": False, "reason": f"only {len(train)} labelled rows (<{min_train})"}

    Xtr = train[FEATURE_COLS].to_numpy()
    ytr = train["label"].astype(int).to_numpy()
    if len(np.unique(ytr)) < 2:
        return {"ok": False, "reason": "training labels are single-class"}

    X_latest = feat[FEATURE_COLS].iloc[[-1]].to_numpy()
    latest_date = feat.index[-1]

    models = _make_models()
    fitted = {}
    for name, mdl in models.items():
        cal, _ = _fit_calibrated(mdl, Xtr, ytr)
        fitted[name] = cal
    p_ens, per = _ensemble_proba(fitted, X_latest)
    prob_up = float(p_ens[0])
    per_model = {k: round(float(v[0]), 4) for k, v in per.items()}

    # Uncertainty from model disagreement; confidence from distance to 0.5
    spread = abs(per_model.get("logit", prob_up) - per_model.get("gbm", prob_up))
    edge = abs(prob_up - 0.5)
    if edge < 0.03 or spread > 0.15:
        conf = "low"
    elif edge < 0.07:
        conf = "medium"
    else:
        conf = "high"

    direction = "up" if prob_up >= 0.5 else "down"
    lean = max(prob_up, 1 - prob_up)
    return {
        "ok": True,
        "as_of": latest_date.date().isoformat(),
        "prob_up": round(prob_up, 4),
        "direction": direction,
        "lean_pct": round(lean * 100, 1),
        "per_model": per_model,
        "model_spread": round(float(spread), 4),
        "confidence": conf,
        "n_train": int(len(train)),
        "note": "Calibrated P(up) over the label horizon. Honest ceiling ~52–55% "
                "accuracy — a lean, not a prophecy. Sizing must stay small.",
    }
