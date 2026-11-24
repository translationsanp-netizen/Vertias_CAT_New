from datetime import timedelta
from phase23_support import phase23, create_subscription, run_tick  # noqa
import test_phase23_scheduled_reporting as T
from sqlalchemy import select
from app.db.models import ReportSubscriptionEvent, ReportSubscriptionExecution

def test_e(phase23):
    created = create_subscription(phase23)
    T._tick_with_worker_killed_after_generation(phase23, now=T.TICK_NOW)
    run_tick(phase23, now_fn=lambda: T.TICK_NOW + timedelta(days=1))
    with phase23["session_factory"]() as s:
        e = s.scalars(select(ReportSubscriptionExecution).where(ReportSubscriptionExecution.subscription_id==created["id"])).one()
        evs = s.scalars(select(ReportSubscriptionEvent).where(ReportSubscriptionEvent.subscription_id==created["id"])).all()
        print("EXEC", e.id[:8], "status", e.status, "snap", e.snapshot_id and e.snapshot_id[:8])
        for x in evs:
            print("EVENT", x.event, "exec", x.execution_id and x.execution_id[:8], "meta", x.metadata_json)
