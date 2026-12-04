from dataclasses import dataclass

from nora.adapters.google_apps_script.mcp_bridge import gas
from nora.modules.administration.client_usage import ClientUsageStore
from nora.modules.administration.maintenance_mode import MaintenanceStore
from nora.modules.contacts.contact_store import initialize_contact_store
from nora.modules.conversations.agent_engine import AgentEngine
from nora.modules.mail.scheduled_mail import MorningMailWorker, ScheduledMailStore
from nora.modules.monitoring.autonomous_discovery import (
    AutonomousSheetDiscoveryWorker,
)
from nora.modules.monitoring.sheet_discovery import SheetDiscoveryStore
from nora.modules.monitoring.system_monitor import ProactiveDataQualityMonitor
from nora.modules.planning.autonomous_jobs import NightlyImprovementWorker
from nora.modules.planning.discovery_session import DiscoverySessionScheduler
from nora.modules.work.reminder_scheduler import (
    ReminderStore,
)
from nora.modules.work.reminders import (
    reminder_store,
)
from nora.platform.queue.work_queue import WorkQueue


@dataclass
class AppServices:
    agent: AgentEngine
    work_queue: WorkQueue
    reminder_store: ReminderStore
    scheduled_mail_store: ScheduledMailStore
    maintenance_store: MaintenanceStore
    client_usage_store: ClientUsageStore
    nightly_improvement_worker: NightlyImprovementWorker
    sheet_discovery_worker: AutonomousSheetDiscoveryWorker
    data_quality_monitor: ProactiveDataQualityMonitor
    morning_mail_worker: MorningMailWorker
    discovery_session: DiscoverySessionScheduler


def build_services() -> AppServices:
    agent = AgentEngine()
    work_queue = WorkQueue()
    initialize_contact_store()
    scheduled_mail_store = ScheduledMailStore()
    maintenance_store = MaintenanceStore()
    development_ideas = agent.development_ideas
    discovery_store = SheetDiscoveryStore()
    sheet_discovery_worker = AutonomousSheetDiscoveryWorker(
        gas,
        agent.admin_registry,
        discovery_store,
        agent.review_sheet_discovery_change,
        agent.notify_data_quality_contact,
        agent._notify_sheet_revocation,
        context_reviewer=agent.review_sheet_discovery_context,
        notify_ai_quota=agent.notify_upper_mind,
        maintenance_active=lambda: bool(
            maintenance_store.status()["active"]
        ),
        discovery_mode_active=lambda: bool(
            maintenance_store.status()["discoveryEnabled"]
        ),
        reviewer_enabled=lambda: agent.model_router.has_enabled_gemini_models,
        context_index=agent.sheet_context_index,
        strategy_recommender=agent.recommend_sheet_discovery,
        local_usage_snapshot=agent.model_router.local_usage_snapshot,
    )
    agent.configure_admin_controls(
        maintenance_store,
        work_queue,
    )
    return AppServices(
        agent=agent,
        work_queue=work_queue,
        reminder_store=reminder_store,
        scheduled_mail_store=scheduled_mail_store,
        maintenance_store=maintenance_store,
        client_usage_store=ClientUsageStore(),
        nightly_improvement_worker=NightlyImprovementWorker(
            development_ideas,
            agent.review_development_ideas,
            agent.notify_upper_mind,
            nightly_maintenance=agent.run_nightly_maintenance,
            operation_store=agent.operation_store,
            idea_mode_active=lambda: bool(
                maintenance_store.status()["ideaEnabled"]
            ),
            discovery_completed=lambda run_date: (
                sheet_discovery_worker.discovery_completed(run_date)
            ),
        ),
        sheet_discovery_worker=sheet_discovery_worker,
        data_quality_monitor=ProactiveDataQualityMonitor(
            gas,
            agent.notify_data_quality_contact,
        ),
        discovery_session=DiscoverySessionScheduler(
            work_queue,
            maintenance_store.status,
            lambda: agent.model_router.has_enabled_gemini_models,
        ),
        morning_mail_worker=MorningMailWorker(
            gas,
            scheduled_mail_store,
            agent.process_inbound_email,
            development_ideas,
            maintenance_store,
        ),
    )
