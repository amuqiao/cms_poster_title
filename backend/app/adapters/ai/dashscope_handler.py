"""DashScope image generation CustomLLM handler for LiteLLM."""
import base64
import os
import time

import httpx
import litellm
from litellm import CustomLLM, ImageResponse, ImageObject


class DashScopeImageLLM(CustomLLM):
    def __init__(self):
        self.api_key = os.environ.get("DASHSCOPE_API_KEY", "")
        self.base_url = os.environ.get(
            "DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/api/v1"
        )

    def image_generation(self, model, prompt, optional_params, logging_obj, **kwargs) -> ImageResponse:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "X-DashScope-Async": "enable",
        }

        size = optional_params.get("size", "1024x1024")
        n = optional_params.get("n", 1)

        submit_resp = httpx.post(
            f"{self.base_url}/services/aigc/text2image/image-synthesis",
            headers=headers,
            json={
                "model": model,
                "input": {"prompt": prompt},
                "parameters": {"size": size, "n": n},
            },
            timeout=30,
        )
        submit_resp.raise_for_status()
        task_id = submit_resp.json()["output"]["task_id"]

        # Poll until done
        poll_headers = {
            "Authorization": f"Bearer {self.api_key}",
        }
        for _ in range(60):
            time.sleep(3)
            poll_resp = httpx.get(
                f"{self.base_url}/tasks/{task_id}",
                headers=poll_headers,
                timeout=30,
            )
            poll_resp.raise_for_status()
            output = poll_resp.json()["output"]
            status = output["task_status"]
            if status == "SUCCEEDED":
                image_urls = [r["url"] for r in output["results"]]
                break
            if status in ("FAILED", "CANCELED"):
                raise litellm.InternalServerError(
                    message=f"DashScope task {task_id} {status}",
                    llm_provider="dashscope",
                    model=model,
                )
        else:
            raise litellm.InternalServerError(
                message=f"DashScope task {task_id} timed out",
                llm_provider="dashscope",
                model=model,
            )

        data = []
        for url in image_urls:
            img_bytes = httpx.get(url, timeout=60).content
            b64 = base64.b64encode(img_bytes).decode()
            data.append(ImageObject(b64_json=b64, revised_prompt=None))

        return ImageResponse(created=int(time.time()), data=data)
