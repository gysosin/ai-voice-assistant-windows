import os
import requests
from typing import List, Dict, Any, Optional


class PerplexityClient:
    """Minimal client for Perplexity Chat Completions API.

    Expects env var `PERPLEXITY_API_KEY` to be set.
    Optionally set `PPLX_MODEL` (default: "llama-3.1-mini").
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        base_url: str = "https://api.perplexity.ai",
        timeout: int = 60,
    ) -> None:
        self.api_key = api_key or os.getenv("PERPLEXITY_API_KEY")
        if not self.api_key:
            raise ValueError(
                "PERPLEXITY_API_KEY is not set. Set it in environment or .env."
            )
        self.model = model or os.getenv("PPLX_MODEL", "llama-3.1-mini")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def chat(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.2,
        max_tokens: Optional[int] = None,
        system_prompt: Optional[str] = None,
        search: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """Send a chat completion request.

        messages: list of {"role": "user|assistant|system", "content": "..."}
        returns the parsed JSON response from the API.
        """
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        body: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
        }
        if max_tokens is not None:
            body["max_tokens"] = max_tokens
        # Some Perplexity models support web search (sonar-*-online). Make it opt-in.
        if search is not None:
            body["search_domain_filter"] = []  # placeholder; API ignores if not applicable
        if system_prompt:
            body["messages"] = (
                [{"role": "system", "content": system_prompt}] + body["messages"]
            )

        resp = requests.post(url, headers=headers, json=body, timeout=self.timeout)
        resp.raise_for_status()
        return resp.json()

    @staticmethod
    def extract_text(response: Dict[str, Any]) -> str:
        """Extract assistant text from a chat completion response."""
        try:
            return response["choices"][0]["message"]["content"].strip()
        except Exception:
            return "(No content in response)"

