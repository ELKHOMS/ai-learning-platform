"""Render the README charts: the adaptive model, and the synthetic demo learner's mastery.

    python -m app.seed_demo --reset && python scripts/make_readme_images.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import plotly  # noqa: E402
import plotly.graph_objects as go  # noqa: E402
from kaleido.scopes.plotly import PlotlyScope  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.catalog import catalog  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.models import User  # noqa: E402
from app.seed_demo import EMAIL  # noqa: E402
from app.services import adaptive, progress  # noqa: E402

OUT = ROOT / "docs" / "images"
OUT.mkdir(parents=True, exist_ok=True)
SCOPE = PlotlyScope(plotlyjs=str(Path(plotly.__file__).parent / "package_data" / "plotly.min.js"))


def save(fig, name, title, note):
    fig.update_layout(title=dict(text=f"{title}<br><sup>{note}</sup>", x=0.02), template="plotly_white",
                      font=dict(family="Inter, Arial", size=14, color="#0f172a"), margin=dict(l=60, r=30, t=90, b=60))
    (OUT / name).write_bytes(SCOPE.transform(fig.to_plotly_json(), format="png", width=900, height=480, scale=2))
    print("wrote", OUT / name)


thetas = [x / 20 for x in range(-60, 61)]
fig = go.Figure()
for d, label, colour in [(1, "easy question", "#16a34a"), (2, "medium", "#4f46e5"), (3, "hard", "#dc2626")]:
    fig.add_scatter(x=thetas, y=[adaptive.p_correct(t, d) for t in thetas], name=label, line=dict(color=colour, width=3))
fig.add_hline(y=adaptive.TARGET, line_dash="dash", line_color="#64748b", annotation_text="target 70%")
fig.update_xaxes(title="Learner ability on the topic (logit)")
fig.update_yaxes(title="Predicted chance of a right answer", tickformat=".0%")
save(fig, "adaptive_model.png", "How the adaptive quiz picks the next question",
     "It serves the question whose predicted success is closest to 70%")

cat = catalog()
with SessionLocal() as db:
    user = db.scalar(select(User).where(User.email == EMAIL))
    if user is None:
        sys.exit("Run python -m app.seed_demo first")
    stats = sorted((t for t in progress.topic_stats(db, cat, user.id) if t.answered), key=lambda t: t.mastery)
fig = go.Figure(go.Bar(y=[t.title for t in stats], x=[t.mastery for t in stats], orientation="h",
                       marker_color=["#dc2626" if t.weak else "#4f46e5" for t in stats],
                       text=[f"{t.correct}/{t.answered} right" for t in stats], textposition="outside"))
fig.update_xaxes(title="Mastery (chance of a medium question right)", tickformat=".0%", range=[0, 1.1])
fig.update_layout(height=600)
save(fig, "demo_mastery.png", "Mastery by topic, with weak topics in red", "Synthetic demo learner from seed_demo")
