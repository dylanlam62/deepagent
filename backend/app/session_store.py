import json
from datetime import datetime
from typing import Any
from uuid import uuid4

import redis.asyncio as redis

from app.config import Settings
from app.schemas import (
    ChatRequest,
    ChatResponse,
    FlowDefinition,
    SaveFlowRequest,
    WorkspaceProfilesBundle,
    WorkspaceSettings,
    WORKSPACE_PROFILE_KEYS,
    default_workspace_profiles_bundle,
)


WORKSPACE_PROFILES_KEY = "workspace:profiles"
WORKSPACE_SETTINGS_KEY = "workspace:settings"


class SessionStore:
    def __init__(self, settings: Settings) -> None:
        self._redis = redis.from_url(settings.redis_url, decode_responses=True)

    async def close(self) -> None:
        await self._redis.aclose()

    async def append_turn(self, request: ChatRequest, response: ChatResponse) -> None:
        key = f"session:{response.session_id}:turns"
        payload = {
            "created_at": datetime.utcnow().isoformat(),
            "request": self._safe_request_dump(request),
            "response": response.model_dump(mode="json"),
        }
        await self._redis.rpush(key, json.dumps(payload))

    async def list_turns(self, session_id: str, *, limit: int = 80) -> list[dict[str, Any]]:
        """Returns recent turns as dicts with request/response (message + answer replay for multi-turn chat)."""

        key = f"session:{session_id}:turns"
        raw_items = await self._redis.lrange(key, -limit, -1)
        return [json.loads(item) for item in raw_items]

    def _safe_request_dump(self, request: ChatRequest) -> dict[str, Any]:
        request_data = request.model_dump()
        request_data.pop("conversation_history", None)
        request_data.pop("workspace_settings", None)
        llm_config = request_data.get("llm_config")
        if llm_config and llm_config.get("api_key"):
            llm_config["api_key"] = "<redacted>"
        return request_data

    async def save_flow(self, request: SaveFlowRequest, owner: str = "finance_user") -> FlowDefinition:
        flow = FlowDefinition(
            id=str(uuid4()),
            name=request.name,
            description=request.description,
            owner=owner,
            prompt_template=request.prompt_template,
            steps=request.steps,
            tags=request.tags,
        )
        await self._redis.hset("flows", flow.id, flow.model_dump_json())
        return flow

    async def list_flows(self) -> list[FlowDefinition]:
        raw_flows = await self._redis.hvals("flows")
        return [FlowDefinition.model_validate_json(raw) for raw in raw_flows]

    async def get_flow(self, flow_id: str) -> FlowDefinition | None:
        raw_flow = await self._redis.hget("flows", flow_id)
        if raw_flow is None:
            return None
        return FlowDefinition.model_validate_json(raw_flow)

    async def get_workspace_profiles(self) -> WorkspaceProfilesBundle:
        raw = await self._redis.get(WORKSPACE_PROFILES_KEY)
        if raw:
            try:
                return WorkspaceProfilesBundle.model_validate_json(raw)
            except Exception:
                pass

        legacy_raw = await self._redis.get(WORKSPACE_SETTINGS_KEY)
        if legacy_raw:
            try:
                legacy_ws = WorkspaceSettings.model_validate_json(legacy_raw)
                seeded = WorkspaceProfilesBundle(
                    profiles={key: legacy_ws.model_copy(deep=True) for key in WORKSPACE_PROFILE_KEYS},
                )
                await self._redis.set(WORKSPACE_PROFILES_KEY, seeded.model_dump_json())
                return seeded
            except Exception:
                pass

        fresh = default_workspace_profiles_bundle()
        await self._redis.set(WORKSPACE_PROFILES_KEY, fresh.model_dump_json())
        return fresh

    async def save_workspace_profiles(self, body: WorkspaceProfilesBundle) -> WorkspaceProfilesBundle:
        normalized = WorkspaceProfilesBundle.model_validate(body.model_dump())
        await self._redis.set(WORKSPACE_PROFILES_KEY, normalized.model_dump_json())
        return normalized

    async def resolve_workspace_settings(self, request: ChatRequest) -> WorkspaceSettings:
        from app.workflow_inference import infer_workspace_profile_key

        key = infer_workspace_profile_key(request)
        bundle = await self.get_workspace_profiles()
        prof = bundle.profiles.get(key)
        if prof is None:
            prof = bundle.profiles.get("general")
        return prof if prof is not None else WorkspaceSettings()
