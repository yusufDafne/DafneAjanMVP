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
    LocalReminderScheduler,
    deliver_reminder_via_gas,
)
from nora.modules.work.reminders import (
    ReminderStore,
    reminder_store,
    set_reminder_scheduler,
)


@dataclass
class AppServices:
    agent: AgentEngine
    reminder_scheduler: LocalReminderScheduler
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
    reminder_scheduler = LocalReminderScheduler(deliver_reminder_via_gas)
    set_reminder_scheduler(reminder_scheduler)
    development_ideas = agent.development_ideas
    return AppServices(
        agent=agent,
        reminder_scheduler=reminder_scheduler,
        reminder_store=reminder_store,
        scheduled_mail_store=scheduled_mail_store,
        maintenance_store=MaintenanceStore(),
        client_usage_store=ClientUsageStore(),
        nightly_improvement_worker=NightlyImprovementWorker(
            development_ideas,
            agent.review_development_ideas,
            agent.notify_upper_mind,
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
