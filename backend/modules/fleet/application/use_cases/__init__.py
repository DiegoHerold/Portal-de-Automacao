from modules.fleet.application.use_cases.administration import (
    DisableAgent,
    DrainAgent,
    EnableAgent,
    ListAgents,
    ResumeAgent,
    SetAgentMaintenance,
    UpdateAgentConfiguration,
)
from modules.fleet.application.use_cases.commands import (
    AcknowledgeAgentCommand,
    ExpireAgentCommands,
    RequestAgentCapabilitiesRefresh,
    RequestAgentDiagnostic,
    RequestAgentUpdate,
)
from modules.fleet.application.use_cases.inventory import (
    GetAgentCapabilities,
    GetAgentCapacity,
    RecordAgentCapabilities,
    RecordAgentCapacity,
    RecordAgentMachineProfile,
)
from modules.fleet.application.use_cases.presence import (
    CloseAgentInstance,
    DetectStaleAgents,
    GetAgent,
    GetAgentHistory,
    GetAgentInstances,
    RecordAgentConnected,
    RecordAgentDisconnected,
    RecordAgentHeartbeat,
    StartAgentInstance,
)
from modules.fleet.application.use_cases.worker_preferences import (
    GetAutomationWorkerPreferences,
    ReplaceAutomationWorkerPreferences,
)

__all__ = [
    "AcknowledgeAgentCommand",
    "CloseAgentInstance",
    "DetectStaleAgents",
    "DisableAgent",
    "DrainAgent",
    "EnableAgent",
    "ExpireAgentCommands",
    "GetAgent",
    "GetAgentCapabilities",
    "GetAgentCapacity",
    "GetAgentHistory",
    "GetAgentInstances",
    "GetAutomationWorkerPreferences",
    "ListAgents",
    "RecordAgentCapabilities",
    "RecordAgentCapacity",
    "RecordAgentConnected",
    "RecordAgentDisconnected",
    "RecordAgentHeartbeat",
    "RecordAgentMachineProfile",
    "RequestAgentCapabilitiesRefresh",
    "RequestAgentDiagnostic",
    "RequestAgentUpdate",
    "ResumeAgent",
    "ReplaceAutomationWorkerPreferences",
    "SetAgentMaintenance",
    "StartAgentInstance",
    "UpdateAgentConfiguration",
]
