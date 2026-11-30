from dataclasses import dataclass

from nora.adapters.google_apps_script.mcp_bridge import gas
from nora.modules.administration.client_usage import ClientUsageStore
from nora.modules.administration.maintenance_mode import MaintenanceStore
from nora.modules.contacts.contact_store import initialize_contact_store
from nora.modules.conversations.agent_engine import AgentEngine
from nora.modules.mail.scheduled_mail import MorningMailWorker, ScheduledMailStore
from nora.modules.monitoring.system_monitor import ProactiveDataQualityMonitor
from nora.modules.planning.autonomous_jobs import NightlyImprovementWorker
from nora.modules.work.reminder_scheduler import (
    ReminderStore,
)
from nora.modules.work.reminders import (
    reminder_store,
)


@dataclass
class AppServices:
    agent: AgentEngine
    reminder_store: ReminderStore
    scheduled_mail_store: ScheduledMailStore
    maintenance_store: MaintenanceStore
    client_usage_store: ClientUsageStore
    nightly_improvement_worker: NightlyImprovementWorker
    data_quality_monitor: ProactiveDataQualityMonitor
    morning_mail_worker: MorningMailWorker


def build_services() -> AppServices:
    agent = AgentEngine()
    initialize_contact_store()
    scheduled_mail_store = ScheduledMailStore()
    development_ideas = agent.development_ideas
    return AppServices(
        agent=agent,
        reminder_store=reminder_store,
        scheduled_mail_store=scheduled_mail_store,
        maintenance_store=MaintenanceStore(),
        client_usage_store=ClientUsageStore(),
        nightly_improvement_worker=NightlyImprovementWorker(
            development_ideas,
            agent.review_development_ideas,
            agent.notify_upper_mind,
            nightly_maintenance=agent.run_nightly_maintenance,
        ),
        data_quality_monitor=ProactiveDataQualityMonitor(
            gas,
            agent.notify_data_quality_contact,
        ),
        morning_mail_worker=MorningMailWorker(
            gas,
            scheduled_mail_store,
            agent.draft_inbound_email_reply,
            development_ideas,
        ),
    )
