"""Providers a workspace can connect. Addresses are fixed here: letting users type any address
would let them aim the server at private networks."""
import os

import httpx

KINDS = {
    "gemini": {"title": "Google Gemini", "type": "gemini", "url": "https://generativelanguage.googleapis.com",
               "keys": "https://aistudio.google.com/apikey"},
    "openai": {"title": "OpenAI", "type": "openai", "url": "https://api.openai.com/v1",
               "max_tokens_field": "max_completion_tokens", "keys": "https://platform.openai.com/api-keys"},
    "anthropic": {"title": "Anthropic", "type": "anthropic", "url": "https://api.anthropic.com",
                  "keys": "https://console.anthropic.com/settings/keys"},
    "groq": {"title": "Groq", "type": "openai", "url": "https://api.groq.com/openai/v1",
             "keys": "https://console.groq.com/keys"},
    "openrouter": {"title": "OpenRouter", "type": "openai", "url": "https://openrouter.ai/api/v1",
                   "keys": "https://openrouter.ai/keys"},
    "deepseek": {"title": "DeepSeek", "type": "openai", "url": "https://api.deepseek.com",
                 "keys": "https://platform.deepseek.com/api_keys"},
}

# Every workspace starts with these three, so that everything can be tried without a key. They are stand-ins:
# they have the name and the price of a real model, and "simulated" is part of the name wherever it is shown.
SIMULATED = {
    "alpha": ("Gemini 3.8 Flash", "simulated", 1.50, 7.50),
    "beta": ("Gemini 3.5 Flash-Lite", "simulated", 0.30, 2.50),
    "gamma": ("Llama 3.2", "simulated", 0.0, 0.0),
}

# USD per 1 million tokens, from Google's price page on 22 Dec 2026. Other prices are typed by the user.
GEMINI_PRICES = {
    "gemini-3.8-flash": (1.50, 7.50),
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "gemini-2.5-flash-lite": (0.10, 0.40),
}


def simulator_name(workspace_id, slot):
    return f"{workspace_id[:16]}-{slot}"


def simulator_url(workspace_id, slot):
    return f"{os.environ['SIMULATOR_URL']}/{simulator_name(workspace_id, slot)}"


class CannotList(Exception):
    pass


async def list_models(client, kind, key):
    """Asks the provider itself. This is also how a key is tested."""
    info = KINDS[kind]
    if kind == "gemini":
        url, headers = f"{info['url']}/v1beta/models?pageSize=200", {"x-goog-api-key": key}
    elif kind == "anthropic":
        url, headers = f"{info['url']}/v1/models?limit=200", {"x-api-key": key, "anthropic-version": "2023-06-01"}
    else:
        url, headers = f"{info['url']}/models", {"authorization": f"Bearer {key}"}
        if kind == "openrouter":  # its model list is public, so it would accept any key
            check = await call(client, f"{info['url']}/key", headers)
            check.raise_for_status()
    data = (await call(client, url, headers)).json()
    if kind == "gemini":
        names = [m["name"].removeprefix("models/") for m in data.get("models", [])
                 if "generateContent" in m.get("supportedGenerationMethods", [])]
        return [{"id": n, "prices": GEMINI_PRICES.get(n)} for n in names]
    found = []
    for m in data.get("data", []):
        prices = None
        if kind == "openrouter" and m.get("pricing"):
            prices = [round(float(m["pricing"][k]) * 1e6, 4) for k in ("prompt", "completion")]
            if min(prices) < 0:  # "auto" routes have no fixed price
                prices = None
        found.append({"id": m["id"], "prices": prices})
    return sorted(found, key=lambda m: m["id"])


async def call(client, url, headers):
    try:
        response = await client.get(url, headers=headers, timeout=10)
    except httpx.HTTPError as e:
        raise CannotList("The provider did not respond. Try again.") from e
    if response.status_code in (400, 401, 403):
        raise CannotList("The provider did not accept this key.")
    if response.status_code != 200:
        raise CannotList(f"The provider answered with status {response.status_code}. Try again later.")
    return response
