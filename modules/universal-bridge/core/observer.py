"""One-shot atomic snapshot ingestion for synthetic fixtures, no polling of LIVE."""
from core.browser_mock import BrowserMockAdapter
from core.mock_worker import MockAdapter
from core.store import StoreError, tenant_id


class Observer:
    def __init__(self, store, myclio, dikidi):
        if type(myclio) not in (MockAdapter, BrowserMockAdapter) or type(dikidi) not in (MockAdapter, BrowserMockAdapter):
            raise StoreError("MOCK_ADAPTERS_ONLY")
        if myclio.origin != "myclio" or dikidi.origin != "dikidi":
            raise StoreError("MOCK_ORIGIN_MISMATCH")
        self.store, self.adapters = store, (myclio, dikidi)

    @staticmethod
    def _observe(adapter, tenant):
        if type(adapter) is BrowserMockAdapter:
            return adapter.observe(tenant)
        return [adapter.lookup(t, entity) for (t, entity) in list(adapter.records) if t == tenant]

    def scan(self, tenant):
        """Complete both observations first. Missing rows never synthesize cancel."""
        tenant_id(tenant)
        try:
            events = []
            for adapter in self.adapters:
                rows = self._observe(adapter,tenant)
                seen = set()
                for e in rows:
                    if not e or e["tenant_id"] != tenant or e["origin"] != adapter.origin:
                        raise StoreError("MOCK_SCOPE")
                    entity = (e["entity_type"],e["source_entity_id"])
                    if entity in seen:
                        raise StoreError("MOCK_INCOMPLETE")
                    seen.add(entity)
                    events.append(e)
            return self.store.enqueue_batch(tenant,events)
        except StoreError:
            self.store.pause(tenant)
            raise
