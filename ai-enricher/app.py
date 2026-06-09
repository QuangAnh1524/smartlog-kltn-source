"""
AI Enricher Service for SmartLog — Hybrid (Gemini + Ollama)
-----------------------------------------------------------
Phân tích log lỗi bằng LLM, enrich với severity + root_cause + explanation
tiếng Việt + suggested action, push vào Loki và gửi Telegram alert.

Hỗ trợ 2 provider:
  - AI_PROVIDER=gemini  (default): Google Gemini Flash API (1-2s/inference)
  - AI_PROVIDER=ollama : Local Llama 3.2 via Ollama (~5min/inference on VMware)

Endpoint:
  POST /enrich       -- list event
  POST /enrich_one   -- single event (debug)
  GET  /health       -- healthcheck cả 2 provider

Env vars:
  AI_PROVIDER       = gemini | ollama
  GEMINI_API_KEY    = (required if provider=gemini)
  GEMINI_MODEL      = gemini-flash-lite-latest
  OLLAMA_URL        = http://host.docker.internal:11434
  OLLAMA_MODEL      = llama3.2:3b
  LOKI_URL          = http://loki:3100
  TG_BOT_TOKEN      = (required for Telegram alert)
  TG_CHAT_ID        = (required for Telegram alert)
  ALERT_MIN_SEV     = high   (gửi Telegram khi severity >= mức này)
"""
import os
import json
import time
import asyncio
from typing import Optional
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
import httpx

PROVIDER     = os.getenv("AI_PROVIDER",   "gemini").lower()
GEMINI_KEY   = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL",  "gemini-flash-lite-latest")
OLLAMA_URL   = os.getenv("OLLAMA_URL",    "http://host.docker.internal:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL",  "llama3.2:3b")
LOKI_URL     = os.getenv("LOKI_URL",      "http://loki:3100")
TG_TOKEN     = os.getenv("TG_BOT_TOKEN",  "")
TG_CHAT      = os.getenv("TG_CHAT_ID",    "")
ALERT_MIN    = os.getenv("ALERT_MIN_SEV", "high")

SEV_RANK = {"low": 1, "medium": 2, "high": 3, "critical": 4}

PROMPT_TEMPLATE = """Bạn là Senior SRE phân tích log lỗi cho hệ thống VAS (Value-Added Services) viễn thông Việt Nam.

Trả về DUY NHẤT một JSON object đúng schema sau, không thêm text:
{{
  "severity": "low" | "medium" | "high" | "critical",
  "root_cause": "<một câu ngắn nêu nguyên nhân cốt lõi>",
  "explanation_vi": "<2-3 câu tiếng Việt giải thích log nói gì, hậu quả>",
  "suggested_action": "<hành động cụ thể on-call nên làm ngay>",
  "confidence": <số 0.0 - 1.0>
}}

Tiêu chí severity:
- critical : data loss, full outage, security breach, payment failed
- high     : partial outage, > 10% user bị ảnh hưởng, core dependency down
- medium   : degraded performance, fallback active, lỗi non-blocking
- low      : isolated error, retry succeeded, warning không hậu quả

Service: {service}
Log message:
{message}
"""

app = FastAPI(title="SmartLog AI Enricher (Hybrid)")


class LogEvent(BaseModel):
    service: str
    message: str
    level: Optional[str] = "ERROR"
    timestamp: Optional[str] = None
    maturity: Optional[str] = None


# ─────────────────────────────────────────────────────────────
# Provider implementations
# ─────────────────────────────────────────────────────────────

async def call_gemini(client: httpx.AsyncClient, message: str, service: str) -> dict:
    prompt = PROMPT_TEMPLATE.format(service=service, message=message[:2000])
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={GEMINI_KEY}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.2,
            "maxOutputTokens": 500,
        },
    }
    r = await client.post(url, json=payload, timeout=30)
    r.raise_for_status()
    data = r.json()
    text = data["candidates"][0]["content"]["parts"][0]["text"]
    return json.loads(text)


async def call_ollama(client: httpx.AsyncClient, message: str, service: str) -> dict:
    prompt = PROMPT_TEMPLATE.format(service=service, message=message[:2000])
    r = await client.post(
        f"{OLLAMA_URL}/api/generate",
        json={
            "model": OLLAMA_MODEL,
            "prompt": prompt,
            "stream": False,
            "format": "json",
            "options": {"temperature": 0.2, "num_predict": 500, "num_ctx": 1024},
        },
        timeout=600,
    )
    r.raise_for_status()
    return json.loads(r.json()["response"])


async def call_llm(client: httpx.AsyncClient, message: str, service: str) -> dict:
    try:
        if PROVIDER == "gemini":
            return await call_gemini(client, message, service)
        return await call_ollama(client, message, service)
    except Exception as e:
        return {
            "severity": "unknown",
            "root_cause": "LLM call failed",
            "explanation_vi": f"Lỗi gọi LLM: {type(e).__name__}: {str(e)[:200]}",
            "suggested_action": "Kiểm tra LLM provider + API key",
            "confidence": 0.0,
        }


# ─────────────────────────────────────────────────────────────
# Side effects: Loki push + Telegram alert
# ─────────────────────────────────────────────────────────────

async def push_to_loki(client: httpx.AsyncClient, event: dict):
    ai = event.get("ai", {})
    payload = {
        "streams": [
            {
                "stream": {
                    "service": event["service"],
                    "level": "AI_ENRICHED",
                    "severity": ai.get("severity", "unknown"),
                    "provider": PROVIDER,
                },
                "values": [
                    [str(int(time.time() * 1e9)), json.dumps(event, ensure_ascii=False)]
                ],
            }
        ]
    }
    try:
        await client.post(f"{LOKI_URL}/loki/api/v1/push", json=payload, timeout=5)
    except Exception:
        pass


async def fire_telegram(client: httpx.AsyncClient, event: dict) -> bool:
    if not (TG_TOKEN and TG_CHAT):
        return False
    ai = event["ai"]
    sev = ai.get("severity", "unknown")
    if SEV_RANK.get(sev, 0) < SEV_RANK.get(ALERT_MIN, 3):
        return False

    emoji = {"critical": "🔴", "high": "🟠", "medium": "🟡", "low": "🟢"}.get(sev, "⚪")
    conf = ai.get("confidence", 0)
    conf_str = f"{conf:.0%}" if isinstance(conf, (int, float)) else str(conf)

    msg = (
        f"{emoji} *{sev.upper()}* — `{event['service']}`\n\n"
        f"*Nguyên nhân:* {ai.get('root_cause', '?')}\n\n"
        f"*Phân tích:*\n{ai.get('explanation_vi', '?')}\n\n"
        f"*Đề xuất:*\n{ai.get('suggested_action', '?')}\n\n"
        f"*Tin cậy AI:* {conf_str}  |  *Engine:* {PROVIDER}\n"
        f"*Log gốc:*\n```\n{event['message'][:400]}\n```"
    )
    try:
        r = await client.post(
            f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
            json={"chat_id": TG_CHAT, "text": msg, "parse_mode": "Markdown"},
            timeout=10,
        )
        return r.status_code == 200
    except Exception:
        return False


# ─────────────────────────────────────────────────────────────
# Endpoints
# ─────────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    info = {
        "provider": PROVIDER,
        "gemini_configured": bool(GEMINI_KEY),
        "telegram_configured": bool(TG_TOKEN and TG_CHAT),
        "loki_url": LOKI_URL,
    }
    if PROVIDER == "ollama":
        try:
            async with httpx.AsyncClient(timeout=5) as c:
                r = await c.get(f"{OLLAMA_URL}/api/tags")
                info["ollama_models"] = [m["name"] for m in r.json().get("models", [])]
        except Exception as e:
            info["ollama_error"] = str(e)
    return info


@app.post("/enrich")
async def enrich(events: list[LogEvent]):
    processed = alerted = errors = 0
    latencies = []
    async with httpx.AsyncClient(timeout=70) as client:
        for ev in events:
            t0 = time.time()
            try:
                ai = await call_llm(client, ev.message, ev.service)
                enriched = {**ev.dict(), "ai": ai, "ai_enriched_at": time.time(), "provider": PROVIDER}
                await push_to_loki(client, enriched)
                if await fire_telegram(client, enriched):
                    alerted += 1
                processed += 1
            except Exception:
                errors += 1
            latencies.append(time.time() - t0)
    return {
        "processed": processed,
        "alerted": alerted,
        "errors": errors,
        "latency_mean_s": round(sum(latencies) / len(latencies), 2) if latencies else 0,
    }


@app.post("/enrich_one")
async def enrich_one(event: LogEvent):
    t0 = time.time()
    async with httpx.AsyncClient(timeout=70) as client:
        ai = await call_llm(client, event.message, event.service)
        enriched = {**event.dict(), "ai": ai, "ai_enriched_at": time.time(), "provider": PROVIDER}
        await push_to_loki(client, enriched)
        alerted = await fire_telegram(client, enriched)
        return {
            "enriched": enriched,
            "alerted": alerted,
            "latency_s": round(time.time() - t0, 3),
        }
