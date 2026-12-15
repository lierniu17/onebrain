"""Extensible Plugin Engine for OneBrain: zero-code plugin.yaml + optional trusted plugin.py."""

from __future__ import annotations

import importlib.util
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from onebrain.packs import (
    _aggregate_bills,
    _aggregate_meetings,
    _validate_bill,
    _validate_meeting,
)

_DOMAIN_RE = re.compile(r"^[a-z][a-z0-9_-]{1,47}$")
_VALID_FIELD_TYPES = frozenset({"string", "integer", "number", "boolean", "list", "object"})
_VALID_AGG_OPS = frozenset(
    {
        "count",
        "sum",
        "avg",
        "min",
        "max",
        "latest",
        "group_count",
        "group_sum",
        "checklist_progress",
    }
)
_VALID_VIEWS = frozenset({"cards", "metrics", "checklist"})
_VALID_BRIDGES = frozenset({"records_only", "index_summary"})


class PluginError(Exception):
    """Raised when a plugin manifest, validation, or action fails."""


class PluginTrustError(PluginError):
    """Raised when a user Python plugin has not been explicitly trusted."""


ValidateFn = Callable[[dict[str, Any], dict[str, Any]], tuple[dict[str, Any], dict[str, Any]]]
AggregateFn = Callable[[list[dict[str, Any]]], dict[str, Any]]
ActionFn = Callable[[dict[str, Any], Any], Any]


@dataclass
class PluginSpec:
    name: str
    domain: str
    title: str
    category: str  # "work" | "life" | "custom"
    description: str
    icon: str = "🧩"
    source: str = "builtin"  # "builtin" | "user"
    kind: str = "yaml"  # "yaml" | "python"
    triggers: list[str] = field(default_factory=list)
    default_sensitivity: str = "normal"
    memory_bridge: str = "records_only"  # "records_only" | "index_summary"
    summary_template: str | None = None
    view: str = "cards"  # "cards" | "metrics" | "checklist"
    skill_snippet: str = ""
    fields: dict[str, dict[str, Any]] = field(default_factory=dict)
    aggregations: list[dict[str, Any]] = field(default_factory=list)
    actions_meta: dict[str, str] = field(default_factory=dict)
    plugin_dir: Path | None = None
    has_python_code: bool = False
    raw_yaml: str = ""
    validate_fn: ValidateFn | None = None
    aggregate_fn: AggregateFn | None = None
    action_fns: dict[str, ActionFn] = field(default_factory=dict)

    def validate_record(
        self, payload: dict[str, Any], metrics: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        out_payload, out_metrics = _validate_declarative_fields(self.fields, payload, metrics)
        if self.validate_fn is not None:
            out_payload, out_metrics = self.validate_fn(out_payload, out_metrics)
        return out_payload, out_metrics

    def aggregate_records(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        if self.aggregate_fn is not None:
            return self.aggregate_fn(rows)
        if self.aggregations:
            return _run_declarative_aggregations(self.aggregations, rows)
        return {"count": len(rows)}

    def format_memory_summary(
        self, title: str, payload: dict[str, Any], metrics: dict[str, Any]
    ) -> str:
        if self.summary_template:
            merged: dict[str, Any] = {"title": title, **payload, **metrics}
            try:
                rendered = self.summary_template.format(**merged).strip()
                if rendered:
                    return f"[{self.title}] {rendered}"
            except KeyError:
                pass
        pieces: list[str] = [f"[{self.title}] {title}"]
        if metrics:
            m_str = ", ".join(f"{k}={v}" for k, v in metrics.items())
            pieces.append(f"({m_str})")
        elif isinstance(payload.get("steps"), list):
            steps_preview = "; ".join(
                str(s.get("item", s)) if isinstance(s, dict) else str(s)
                for s in payload["steps"][:6]
            )
            if steps_preview:
                pieces.append(f": {steps_preview}")
        elif payload.get("note"):
            pieces.append(f"- {payload['note']}")
        return " ".join(pieces)

    def to_public_dict(
        self,
        *,
        enabled: bool = True,
        trusted: bool = True,
        pinned: bool = False,
        include_schema: bool = True,
    ) -> dict[str, Any]:
        base: dict[str, Any] = {
            "name": self.name,
            "domain": self.domain,
            "title": self.title,
            "category": self.category,
            "description": self.description,
            "icon": self.icon,
            "source": self.source,
            "kind": self.kind,
            "enabled": enabled,
            "trusted": trusted,
            "pinned": pinned,
            "has_python_code": self.has_python_code,
            "memory_bridge": self.memory_bridge,
            "view": self.view,
            "triggers": list(self.triggers),
            "default_sensitivity": self.default_sensitivity,
            "skill_snippet": self.skill_snippet,
        }
        if include_schema:
            base["fields"] = dict(self.fields)
            base["aggregations"] = list(self.aggregations)
            base["actions"] = dict(self.actions_meta)
            base["raw_yaml"] = self.raw_yaml
        return base


def validate_domain_name(domain: str) -> str:
    norm = domain.strip().lower()
    if not _DOMAIN_RE.match(norm):
        raise PluginError(
            f"Invalid plugin domain '{domain}'. Use 2-48 chars matching [a-z][a-z0-9_-]*."
        )
    return norm


def _coerce_and_check_field(field_name: str, spec: dict[str, Any], value: Any) -> Any:
    ftype = str(spec.get("type", "string")).strip().lower()
    if ftype not in _VALID_FIELD_TYPES:
        raise PluginError(f"Unsupported field type '{ftype}' for field '{field_name}'")

    if ftype == "string":
        if not isinstance(value, str):
            raise ValueError(f"Field '{field_name}' must be a string")
        out: Any = value
    elif ftype == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"Field '{field_name}' must be an exact integer")
        out = value
    elif ftype == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"Field '{field_name}' must be a number")
        out = float(value) if isinstance(value, float) else int(value)
    elif ftype == "boolean":
        if not isinstance(value, bool):
            raise ValueError(f"Field '{field_name}' must be a boolean")
        out = value
    elif ftype == "list":
        if not isinstance(value, list):
            raise ValueError(f"Field '{field_name}' must be a list")
        out = value
    else:  # object
        if not isinstance(value, dict):
            raise ValueError(f"Field '{field_name}' must be an object")
        out = value

    if "enum" in spec and isinstance(spec["enum"], list) and out not in spec["enum"]:
        raise ValueError(f"Field '{field_name}' must be one of {spec['enum']}")
    if isinstance(out, (int, float)) and not isinstance(out, bool):
        if "min" in spec and out < spec["min"]:
            raise ValueError(f"Field '{field_name}' must be >= {spec['min']}")
        if "max" in spec and out > spec["max"]:
            raise ValueError(f"Field '{field_name}' must be <= {spec['max']}")
    return out


def _validate_declarative_fields(
    fields_schema: dict[str, dict[str, Any]],
    payload: dict[str, Any],
    metrics: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    if not fields_schema:
        return dict(payload), dict(metrics)

    out_payload = dict(payload)
    out_metrics = dict(metrics)
    for fname, fspec in fields_schema.items():
        if not isinstance(fspec, dict):
            continue
        if fname not in out_payload or out_payload[fname] is None:
            if "default" in fspec:
                out_payload[fname] = fspec["default"]
            elif fspec.get("required"):
                raise ValueError(f"Missing required field '{fname}' in payload")
            else:
                continue
        checked = _coerce_and_check_field(fname, fspec, out_payload[fname])
        out_payload[fname] = checked
        if (
            fspec.get("metric")
            and isinstance(checked, (int, float))
            and not isinstance(checked, bool)
        ):
            out_metrics[fname] = checked
    return out_payload, out_metrics


def _extract_numeric(row: dict[str, Any], field_name: str) -> float | None:
    metrics = row.get("metrics") or {}
    payload = row.get("payload") or {}
    val = metrics.get(field_name, payload.get(field_name))
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    return float(val)


def _run_declarative_aggregations(
    specs: list[dict[str, Any]], rows: list[dict[str, Any]]
) -> dict[str, Any]:
    result: dict[str, Any] = {"record_count": len(rows)}
    for agg in specs:
        name = str(agg.get("name", "")).strip()
        op = str(agg.get("op", "")).strip().lower()
        fld = str(agg.get("field", "")).strip()
        if not name or op not in _VALID_AGG_OPS:
            continue

        if op == "count":
            result[name] = len(rows)
        elif op in {"sum", "avg", "min", "max"}:
            nums = [n for r in rows if (n := _extract_numeric(r, fld)) is not None]
            if not nums:
                result[name] = 0 if op == "sum" else None
            elif op == "sum":
                total = sum(nums)
                result[name] = int(total) if total.is_integer() else round(total, 4)
            elif op == "avg":
                result[name] = round(sum(nums) / len(nums), 2)
            elif op == "min":
                m = min(nums)
                result[name] = int(m) if m.is_integer() else round(m, 4)
            elif op == "max":
                m = max(nums)
                result[name] = int(m) if m.is_integer() else round(m, 4)
        elif op == "latest":
            latest_val: Any = None
            for r in rows:  # rows already sorted newest first (ts DESC)
                metrics = r.get("metrics") or {}
                payload = r.get("payload") or {}
                if fld in metrics and metrics[fld] is not None:
                    latest_val = metrics[fld]
                    break
                if fld in payload and payload[fld] is not None:
                    latest_val = payload[fld]
                    break
            result[name] = latest_val
        elif op == "group_count":
            groups: dict[str, int] = {}
            for r in rows:
                key = str((r.get("payload") or {}).get(fld, "未分类"))
                groups[key] = groups.get(key, 0) + 1
            result[name] = groups
        elif op == "group_sum":
            group_by = str(agg.get("group_by", "category")).strip()
            gsum: dict[str, float] = {}
            for r in rows:
                num = _extract_numeric(r, fld)
                if num is None:
                    continue
                gkey = str((r.get("payload") or {}).get(group_by, "未分类"))
                gsum[gkey] = round(gsum.get(gkey, 0.0) + num, 4)
            result[name] = gsum
        elif op == "checklist_progress":
            total_steps = 0
            done_steps = 0
            for r in rows:
                items = (r.get("payload") or {}).get(fld, [])
                if not isinstance(items, list):
                    continue
                for item in items:
                    total_steps += 1
                    if isinstance(item, dict):
                        if (
                            item.get("done") is True
                            or str(item.get("status", "")).lower() == "done"
                        ):
                            done_steps += 1
            pct = round((done_steps / total_steps) * 100, 1) if total_steps > 0 else 0.0
            result[name] = {"done": done_steps, "total": total_steps, "percent": pct}
    return result


def parse_plugin_yaml(
    yaml_text: str, *, source: str = "user", plugin_dir: Path | None = None
) -> PluginSpec:
    try:
        data = yaml.safe_load(yaml_text)
    except yaml.YAMLError as exc:
        raise PluginError(f"Invalid plugin.yaml syntax: {exc}") from exc
    if not isinstance(data, dict):
        raise PluginError("plugin.yaml root must be a YAML mapping")

    domain = validate_domain_name(str(data.get("domain") or data.get("name") or ""))
    name = str(data.get("name") or domain).strip()
    title = str(data.get("title") or name).strip()
    category = str(data.get("category") or "custom").strip().lower()
    if category not in {"work", "life", "custom"}:
        category = "custom"
    description = str(data.get("description") or f"{title} structured plugin").strip()
    icon = str(data.get("icon") or "🧩").strip()
    triggers = [str(t).strip() for t in (data.get("triggers") or []) if str(t).strip()]
    default_sens = str(data.get("default_sensitivity") or "normal").strip().lower()
    if default_sens not in {"normal", "private", "confidential"}:
        default_sens = "normal"
    memory_bridge = str(data.get("memory_bridge") or "records_only").strip().lower()
    if memory_bridge not in _VALID_BRIDGES:
        raise PluginError(
            f"Invalid memory_bridge '{memory_bridge}'. Expected {sorted(_VALID_BRIDGES)}"
        )
    view = str(data.get("view") or "cards").strip().lower()
    if view not in _VALID_VIEWS:
        raise PluginError(f"Invalid view '{view}'. Expected {sorted(_VALID_VIEWS)}")

    fields_raw = data.get("fields") or {}
    if not isinstance(fields_raw, dict):
        raise PluginError("plugin.yaml 'fields' must be a mapping")
    fields_norm: dict[str, dict[str, Any]] = {}
    for k, v in fields_raw.items():
        if isinstance(v, dict):
            ftype = str(v.get("type", "string")).strip().lower()
            if ftype not in _VALID_FIELD_TYPES:
                raise PluginError(f"Unsupported field type '{ftype}' in field '{k}'")
            fields_norm[str(k)] = dict(v)

    aggs_raw = data.get("aggregations") or []
    if not isinstance(aggs_raw, list):
        raise PluginError("plugin.yaml 'aggregations' must be a list")
    aggs_norm: list[dict[str, Any]] = []
    for item in aggs_raw:
        if isinstance(item, dict):
            op = str(item.get("op", "")).strip().lower()
            if op not in _VALID_AGG_OPS:
                raise PluginError(f"Unsupported aggregation op '{op}'")
            aggs_norm.append(dict(item))

    snippet = str(data.get("skill_snippet") or "").strip()
    if not snippet:
        field_names = ", ".join(fields_norm.keys())
        snippet = (
            f"Use record_add(domain='{domain}') with payload fields: {field_names}."
            if field_names
            else f"Use record_add(domain='{domain}') to log {title} records."
        )

    summary_tmpl = data.get("summary_template")
    return PluginSpec(
        name=name,
        domain=domain,
        title=title,
        category=category,
        description=description,
        icon=icon,
        source=source,
        kind="yaml",
        triggers=triggers,
        default_sensitivity=default_sens,
        memory_bridge=memory_bridge,
        summary_template=str(summary_tmpl) if summary_tmpl else None,
        view=view,
        skill_snippet=snippet,
        fields=fields_norm,
        aggregations=aggs_norm,
        plugin_dir=plugin_dir,
        has_python_code=False,
        raw_yaml=yaml_text,
    )


def _load_python_extension(spec: PluginSpec, py_path: Path) -> PluginSpec:
    mod_name = f"onebrain_user_plugin_{spec.domain}_{abs(hash(str(py_path)))}"
    mod_spec = importlib.util.spec_from_file_location(mod_name, str(py_path))
    if mod_spec is None or mod_spec.loader is None:
        raise PluginError(f"Could not load Python extension from {py_path}")
    module = importlib.util.module_from_spec(mod_spec)
    mod_spec.loader.exec_module(module)

    val_fn = getattr(module, "validate", None)
    agg_fn = getattr(module, "aggregate", None)
    actions_obj = getattr(module, "ACTIONS", None)
    actions_fns: dict[str, ActionFn] = {}
    actions_meta: dict[str, str] = {}
    if isinstance(actions_obj, dict):
        for act_name, act_fn in actions_obj.items():
            if callable(act_fn):
                actions_fns[str(act_name)] = act_fn
                doc = (getattr(act_fn, "__doc__", None) or f"Run plugin action {act_name}").strip()
                actions_meta[str(act_name)] = doc.splitlines()[0]

    spec.kind = "python"
    spec.validate_fn = val_fn if callable(val_fn) else None
    spec.aggregate_fn = agg_fn if callable(agg_fn) else None
    spec.action_fns = actions_fns
    spec.actions_meta = actions_meta
    return spec


# --- Built-in Reference Plugins ---------------------------------------------

_BUILTIN_HEALTH_YAML = """name: health
domain: health
title: 健康与体征
category: life
icon: "❤️"
description: 记录体重、睡眠、血压与日常体检指标，自动计算均值与最新值
triggers: ["体重", "睡眠", "血压", "体检", "健康", "health", "weight", "sleep"]
default_sensitivity: private
memory_bridge: index_summary
view: metrics
skill_snippet: "Use record_add(domain='health') with payload fields weight_kg, sleep_hours, bp_sys, bp_dia, or note."
fields:
  weight_kg:
    type: number
    min: 10
    max: 500
    metric: true
    unit: kg
  sleep_hours:
    type: number
    min: 0
    max: 24
    metric: true
    unit: h
  bp_sys:
    type: integer
    min: 50
    max: 260
    metric: true
    unit: mmHg
  bp_dia:
    type: integer
    min: 30
    max: 180
    metric: true
    unit: mmHg
  note:
    type: string
aggregations:
  - name: avg_weight_kg
    op: avg
    field: weight_kg
  - name: latest_weight_kg
    op: latest
    field: weight_kg
  - name: avg_sleep_hours
    op: avg
    field: sleep_hours
"""

_BUILTIN_STUDY_PLAN_YAML = """name: study_plan
domain: study_plan
title: 学习计划与进度
category: work
icon: "📚"
description: 追踪开源项目学习路线、简历项目清单与分步打卡进度
triggers: ["学习", "计划", "进度", "简历", "study", "roadmap", "plan"]
default_sensitivity: normal
memory_bridge: index_summary
view: checklist
skill_snippet: "Use record_add(domain='study_plan') with payload.steps (list of {order, item, status: pending|done}) and optional goal."
fields:
  goal:
    type: string
  steps:
    type: list
    required: true
  note:
    type: string
aggregations:
  - name: checklist_progress
    op: checklist_progress
    field: steps
"""


def get_builtin_plugins() -> dict[str, PluginSpec]:
    meeting = PluginSpec(
        name="meeting",
        domain="meeting",
        title="会议纪要与待办",
        category="work",
        icon="📋",
        description="Work meeting decisions, attendees, and open action-item tracker.",
        source="builtin",
        kind="python",
        triggers=["会议", "纪要", "评审", "行动项", "meeting", "sync", "decision"],
        default_sensitivity="normal",
        memory_bridge="records_only",
        view="cards",
        skill_snippet="Use record_add(domain='meeting') to log attendees, decisions, and action_items.",
        fields={
            "attendees": {"type": "list"},
            "decisions": {"type": "list"},
            "action_items": {"type": "list"},
        },
        has_python_code=True,
        validate_fn=_validate_meeting,
        aggregate_fn=_aggregate_meetings,
    )
    bill = PluginSpec(
        name="bill",
        domain="bill",
        title="日常账单精算",
        category="life",
        icon="💰",
        description="Personal expense/refund/income ledger with exact integer-cent math and cross-channel deduplication.",
        source="builtin",
        kind="python",
        triggers=["账单", "消费", "花了", "支出", "退款", "记账", "bill", "expense"],
        default_sensitivity="normal",
        memory_bridge="records_only",
        view="metrics",
        skill_snippet="Use record_add(domain='bill') with integer amount_cents, tx_type, and optional dedup_key.",
        fields={
            "amount_cents": {"type": "integer", "required": True, "min": 0, "metric": True},
            "tx_type": {
                "type": "string",
                "default": "expense",
                "enum": ["expense", "refund", "income", "internal_transfer"],
            },
            "currency": {"type": "string", "default": "CNY"},
            "category": {"type": "string", "default": "未分类"},
            "channel": {"type": "string", "default": "manual"},
        },
        has_python_code=True,
        validate_fn=_validate_bill,
        aggregate_fn=_aggregate_bills,
    )
    health = parse_plugin_yaml(_BUILTIN_HEALTH_YAML, source="builtin")
    study_plan = parse_plugin_yaml(_BUILTIN_STUDY_PLAN_YAML, source="builtin")
    return {
        meeting.domain: meeting,
        bill.domain: bill,
        health.domain: health,
        study_plan.domain: study_plan,
    }


def discover_plugins(
    home: Path,
    *,
    trusted_domains: set[str] | None = None,
) -> dict[str, PluginSpec]:
    """Discover built-in plugins and user plugins under <home>/plugins/<name>/."""
    plugins = get_builtin_plugins()
    plugins_root = home / "plugins"
    if not plugins_root.is_dir():
        return plugins

    trusted = trusted_domains or set()
    for entry in sorted(plugins_root.iterdir()):
        if not entry.is_dir():
            continue
        yaml_path = entry / "plugin.yaml"
        if not yaml_path.is_file():
            continue
        try:
            yaml_text = yaml_path.read_text(encoding="utf-8")
            spec = parse_plugin_yaml(yaml_text, source="user", plugin_dir=entry)
        except PluginError:
            continue

        py_path = entry / "plugin.py"
        if py_path.is_file():
            spec.has_python_code = True
            spec.kind = "python"
            if spec.domain in trusted:
                spec = _load_python_extension(spec, py_path)
        plugins[spec.domain] = spec
    return plugins


def match_plugin_query(spec: PluginSpec, query: str) -> bool:
    q = query.strip().lower()
    if not q:
        return True
    haystack = " ".join(
        [
            spec.name,
            spec.domain,
            spec.title,
            spec.category,
            spec.description,
            " ".join(spec.triggers),
            " ".join(spec.fields.keys()),
        ]
    ).lower()
    return q in haystack
