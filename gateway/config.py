"""Loads config.yaml. Secrets are never in the file, only the names of env variables."""
import hashlib
import os
from dataclasses import dataclass, field

import yaml


@dataclass(frozen=True)
class Provider:
    name: str
    type: str
    base_url: str
    api_key: str = ""
    max_tokens_field: str = "max_tokens"


@dataclass(frozen=True)
class Target:
    provider: Provider
    model: str
    input_per_m: float
    output_per_m: float
    scope: str = ""  # workspace id; workspaces never share breakers or limits

    @property
    def key(self) -> str:
        return f"{self.scope}:{self.id}" if self.scope else self.id

    @property
    def label(self) -> str:
        """For metrics. Users can type any model name, so workspaces share one label."""
        return "workspace" if self.scope else self.id

    @property
    def id(self) -> str:
        return f"{self.provider.name}/{self.model}"

    def cost(self, tokens_in: int, tokens_out: int) -> int:
        """Micro-dollars. A price of $1.50 per 1M tokens is 1.5 micro-dollars per token."""
        exact = tokens_in * self.input_per_m + tokens_out * self.output_per_m
        return int(-(-round(exact, 6) // 1))  # round up, never undercharge


@dataclass(frozen=True)
class Space:
    """The routes one customer can use. The config file is one space, each workspace is another."""
    id: str
    routes: dict
    hedge: frozenset = frozenset()
    cache: frozenset = frozenset()
    learn: frozenset = frozenset()
    keep_text: bool = False
    releases: dict = field(default_factory=dict)  # route name -> Release


@dataclass(frozen=True)
class Team:
    name: str
    rpm: int
    tpm: int
    monthly_budget_usd: float
    routes: tuple = ()
    mask_personal_data: bool = False
    batch: bool = False
    max_tokens: int = 0  # 0 = no extra limit on answer length
    space: Space = None
    key_id: str = ""
    quiet: bool = False  # the console's own work: paid and logged, but kept apart from users' traffic

    @property
    def owner(self) -> str:
        """Who shares cached answers and learned scores: one team, or all keys of a workspace."""
        return self.space.id or self.name

    @property
    def label(self) -> str:
        return "workspace" if self.space.id else self.name

    @property
    def budget_micro(self) -> int:
        return round(self.monthly_budget_usd * 1_000_000)


@dataclass
class Settings:
    first_token_timeout_s: float = 8
    attempt_timeout_s: float = 30
    route_deadline_s: float = 60
    default_max_tokens: int = 2048
    on_redis_failure: str = "closed"  # closed = refuse with 503, open = allow without limits
    breaker_enabled: bool = True
    breaker_window_calls: int = 20
    breaker_min_failures: int = 5
    breaker_failure_rate: float = 0.5
    breaker_open_s: float = 5
    hedge_routes: list = field(default_factory=list)
    hedge_default_s: float = 1.0   # used until 10 answers have been timed
    hedge_min_s: float = 0.1
    hedge_ratio: float = 0.1       # at most 1 hedge per 10 requests over time
    hedge_burst: int = 50
    cache_routes: list = field(default_factory=list)
    cache_ttl_s: int = 300
    adaptive_limits: bool = True
    limit_start: int = 20          # calls at once per provider model, per gateway copy
    limit_min: int = 2
    limit_max: int = 500
    batch_share: float = 0.75      # batch work may use at most this part of the places
    slowdown_tolerance: float = 2.0
    queue_wait_s: float = 1.0
    learn_routes: list = field(default_factory=list)
    quality_floor: float = 0.85
    memory: float = 0.99           # 0.99 = about the last 100 votes count


@dataclass
class Config:
    settings: Settings
    routes: dict
    teams_by_hash: dict
    skipped: list = field(default_factory=list)

    def team_for(self, key: str):
        return self.teams_by_hash.get(hashlib.sha256(key.encode()).hexdigest())

    @property
    def teams(self):
        return list(self.teams_by_hash.values())

    @property
    def targets(self):
        return list({t.id: t for chain in self.routes.values() for t in chain}.values())


def load(path: str) -> Config:
    with open(path) as f:
        raw = yaml.safe_load(f)

    providers, skipped = {}, []
    for name, p in raw["providers"].items():
        url = os.getenv(p["base_url_env"], "") if "base_url_env" in p else p["base_url"]
        key = os.getenv(p["api_key_env"], "") if "api_key_env" in p else ""
        if not url or ("api_key_env" in p and not key):
            skipped.append(name)  # not set up on this machine, leave it out of every route
            continue
        providers[name] = Provider(name, p["type"], url.rstrip("/"), key,
                                   p.get("max_tokens_field", "max_tokens"))

    routes = {}
    for route, chain in raw["routes"].items():
        for t in chain:
            if t["provider"] not in raw["providers"]:
                raise ValueError(f"route {route}: unknown provider {t['provider']}")
        usable = [Target(providers[t["provider"]], t["model"], t["input_per_m"], t["output_per_m"])
                  for t in chain if t["provider"] in providers]
        if usable:
            routes[route] = usable

    settings = Settings(**raw.get("settings", {}))
    space = Space("", routes, frozenset(settings.hedge_routes), frozenset(settings.cache_routes),
                  frozenset(settings.learn_routes))
    teams = {}
    for t in raw["teams"]:
        key = os.getenv(t["key_env"], "")
        if not key:
            continue
        digest = hashlib.sha256(key.encode()).hexdigest()
        if digest in teams:
            raise ValueError(f"team {t['name']}: same key as team {teams[digest].name}")
        teams[digest] = Team(t["name"], t["rpm"], t["tpm"], t["monthly_budget_usd"],
                             tuple(t.get("routes", ())), t.get("mask_personal_data", False),
                             t.get("priority", "interactive") == "batch", t.get("max_tokens", 0), space)
    return Config(settings, routes, teams, skipped)
