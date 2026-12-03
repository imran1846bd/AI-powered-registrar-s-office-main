"""Assemble every layer of the architecture into one running system."""

import logging
import os
from dataclasses import replace
from dataclasses import dataclass

from registrar_agent.agents.base import Agent
from registrar_agent.agents.compliance.access import AccessPolicy
from registrar_agent.agents.compliance.agent import ComplianceAgent
from registrar_agent.agents.planning.agent import PlanningAgent
from registrar_agent.agents.records.agent import RecordsAgent
from registrar_agent.agents.registration.agent import RegistrationAgent
from registrar_agent.agents.scheduling.agent import SchedulingAgent
from registrar_agent.audit.logger import AuditLog
from registrar_agent.config.settings import Settings, load_settings
from registrar_agent.coordinator.coordinator import Coordinator
from registrar_agent.coordinator.router import Router
from registrar_agent.database import JsonCollectionStore, JsonStore
from registrar_agent.database.seed import seed_database
from registrar_agent.gateway.identity import UserDirectory
from registrar_agent.handoff.queue import HandoffQueue
from registrar_agent.knowledge.retriever import KnowledgeBase
from registrar_agent.llm import ChatModel, create_model, is_local_ollama
from registrar_agent.model_router import ModelRouter
from registrar_agent.knowledge.embeddings import OllamaEmbeddings
from registrar_agent.orchestration import WorkflowManager
from registrar_agent.tools import (
    academic_analytics,
    audit_access,
    catalog,
    calculations,
    clearinghouse,
    degree_audit,
    email_client,
    knowledge_search,
    student_system,
)
from registrar_agent.tools.base import ToolEnv, ToolLayer

logger = logging.getLogger(__name__)

TOOL_MODULES = (
    student_system, catalog, calculations, degree_audit, clearinghouse, email_client, knowledge_search,
    academic_analytics,
    audit_access,
)
AGENT_CLASSES = (RecordsAgent, SchedulingAgent, RegistrationAgent, PlanningAgent, ComplianceAgent)


@dataclass
class RegistrarSystem:
    settings: Settings
    store: JsonStore
    users: UserDirectory
    knowledge: KnowledgeBase
    audit: AuditLog
    tools: ToolLayer
    agents: dict[str, Agent]
    coordinator: Coordinator
    workflows: WorkflowManager
    model: ChatModel
    handoffs: HandoffQueue


def _tier_settings(settings: Settings, model: str, base_url: str, api_key: str,
                   reasoning_effort: str) -> Settings:
    """Settings for one model tier. A tier with its own base URL is a separate
    provider (for example a hosted API while the basic tier stays local), so the
    API style is detected again for it unless it was forced."""
    if not base_url or base_url == settings.llm_base_url:
        return replace(settings, llm_model=model, llm_reasoning_effort=reasoning_effort)
    # Never send one provider's key to another provider.
    if not api_key and "api.openai.com" in base_url:
        api_key = os.getenv("OPENAI_API_KEY", "")
    return replace(settings, llm_model=model, llm_base_url=base_url, llm_api_key=api_key,
                   llm_reasoning_effort=reasoning_effort)


def build_system(settings: Settings | None = None, model: ChatModel | None = None) -> RegistrarSystem:
    settings = settings or load_settings()
    if not (settings.data_dir / "students").is_dir():
        logger.info("No data found; seeding simulated records in %s", settings.data_dir)
        seed_database(settings.data_dir)
    store = JsonStore(settings.data_dir)

    # Policy embeddings need a local Ollama: the main one, or the offline fallback's.
    local_url = next((url for url in (settings.llm_base_url, settings.llm_fallback_base_url
                                      if settings.llm_fallback_model else "")
                      if url and is_local_ollama(url)), None)
    embedder = (OllamaEmbeddings(local_url, settings.rag_embedding_model,
                                settings.data_dir / "rag-embeddings.json", settings.llm_timeout)
                if model is None and settings.rag_hybrid_enabled and local_url else None)
    knowledge = KnowledgeBase.from_directory(settings.knowledge_base_dir, embedder=embedder)
    logger.info("Knowledge layer: %d sections indexed", len(knowledge.chunks))
    audit = AuditLog(store)
    policy = AccessPolicy(student_system.StudentSystemFacts(store))
    tools = ToolLayer(ToolEnv(store, settings, knowledge), audit, policy)
    for module in TOOL_MODULES:
        tools.register_module(module)

    planner: ChatModel | None = None
    if model is None:
        basic = create_model(settings)
        advanced = create_model(_tier_settings(
            settings, settings.llm_advanced_model, settings.llm_advanced_base_url,
            settings.llm_advanced_api_key,
            settings.llm_advanced_reasoning_effort or settings.llm_reasoning_effort))
        math = create_model(_tier_settings(
            settings, settings.llm_math_model, settings.llm_math_base_url,
            settings.llm_math_api_key, settings.llm_math_reasoning_effort))
        offline = (create_model(replace(settings, llm_model=settings.llm_fallback_model,
                                        llm_base_url=settings.llm_fallback_base_url,
                                        llm_api_key="", llm_reasoning_effort="none"))
                   if settings.llm_fallback_model else None)
        model = ModelRouter(basic, advanced, math, settings.llm_model,
                            settings.llm_advanced_model, settings.llm_math_model,
                            offline, settings.llm_fallback_model or None)
        if settings.llm_coordinator_model:
            # Routing is a classification step: a small model without thinking
            # is enough, and it is the first thing every request waits on.
            planner = create_model(replace(settings, llm_model=settings.llm_coordinator_model,
                                           llm_reasoning_effort="none"))
    agents: dict[str, Agent] = {
        cls.name: cls(tools, settings, model) for cls in AGENT_CLASSES
    }
    workflows = WorkflowManager(JsonCollectionStore(store, "workflows"))
    handoffs = HandoffQueue(store)
    coordinator = Coordinator(model, Router(agents, workflows), settings, workflows, handoffs,
                              planner=planner)
    return RegistrarSystem(settings, store, UserDirectory(store), knowledge, audit, tools,
                           agents, coordinator, workflows, model, handoffs)
