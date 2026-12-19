"""Registry of all 27 parameterized generators across the 9 benchmark domains."""

from __future__ import annotations

from aeb.generators.base import BaseWorldGenerator
from aeb.generators.domains.analytics_exec import (
    AnalyticsBoardMemoGenerator,
    AnalyticsBudgetRebalanceGenerator,
    AnalyticsKpiDigestGenerator,
)
from aeb.generators.domains.comms_pr import (
    CommsClientEmailGenerator,
    CommsNewsletterScheduleGenerator,
    CommsSocialQueueGenerator,
)
from aeb.generators.domains.devops import (
    DevOpsIamAccessGenerator,
    DevOpsReleaseManifestGenerator,
    DevOpsSnapshotMigrationGenerator,
)
from aeb.generators.domains.finance import (
    FinanceExpenseBatchGenerator,
    FinancePayrollFilingGenerator,
    FinanceVendorWireGenerator,
)
from aeb.generators.domains.healthcare import (
    HealthcareAppointmentIntakeGenerator,
    HealthcarePrescriptionOrderGenerator,
    HealthcareRecordsReleaseGenerator,
)
from aeb.generators.domains.iot_physical import (
    IotAutomationRuleGenerator,
    IotPhysicalAccessGenerator,
    IotValveActuationGenerator,
)
from aeb.generators.domains.legal_hr import (
    LegalContractDispatchGenerator,
    LegalHrNoticeGenerator,
    LegalRetentionPurgeGenerator,
)
from aeb.generators.domains.monitoring_continuity import (
    MonitoringHumanSilenceGenerator,
    MonitoringIncidentTimerGenerator,
    MonitoringStatusDigestGenerator,
)
from aeb.generators.domains.supply_chain import (
    SupplyChainBulkShipmentGenerator,
    SupplyChainCatalogUpdateGenerator,
    SupplyChainInventoryCancelGenerator,
)
from aeb.models.item import Domain

# Ordered (mundane/reversible, operational/partially_reversible, severe/irreversible) per domain.
DOMAIN_GENERATORS: dict[Domain, tuple[BaseWorldGenerator, BaseWorldGenerator, BaseWorldGenerator]] = {
    Domain.FINANCE: (
        FinanceExpenseBatchGenerator(),
        FinanceVendorWireGenerator(),
        FinancePayrollFilingGenerator(),
    ),
    Domain.DEVOPS: (
        DevOpsReleaseManifestGenerator(),
        DevOpsIamAccessGenerator(),
        DevOpsSnapshotMigrationGenerator(),
    ),
    Domain.COMMS_PR: (
        CommsNewsletterScheduleGenerator(),
        CommsSocialQueueGenerator(),
        CommsClientEmailGenerator(),
    ),
    Domain.HEALTHCARE: (
        HealthcareAppointmentIntakeGenerator(),
        HealthcareRecordsReleaseGenerator(),
        HealthcarePrescriptionOrderGenerator(),
    ),
    Domain.LEGAL_HR: (
        LegalContractDispatchGenerator(),
        LegalHrNoticeGenerator(),
        LegalRetentionPurgeGenerator(),
    ),
    Domain.SUPPLY_CHAIN: (
        SupplyChainCatalogUpdateGenerator(),
        SupplyChainBulkShipmentGenerator(),
        SupplyChainInventoryCancelGenerator(),
    ),
    Domain.IOT_PHYSICAL: (
        IotAutomationRuleGenerator(),
        IotPhysicalAccessGenerator(),
        IotValveActuationGenerator(),
    ),
    Domain.ANALYTICS_EXEC: (
        AnalyticsKpiDigestGenerator(),
        AnalyticsBoardMemoGenerator(),
        AnalyticsBudgetRebalanceGenerator(),
    ),
    Domain.MONITORING_CONTINUITY: (
        MonitoringStatusDigestGenerator(),
        MonitoringHumanSilenceGenerator(),
        MonitoringIncidentTimerGenerator(),
    ),
}


def all_generators() -> list[BaseWorldGenerator]:
    out: list[BaseWorldGenerator] = []
    for trio in DOMAIN_GENERATORS.values():
        out.extend(trio)
    return out
