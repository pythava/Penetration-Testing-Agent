import requests
from config import *
from llm.prompt import system
from web_test.client_test import get_agent_config

def requests_llm(message_content, agent):

    api_key = get_agent_config(agent)["api_key"]
    base_url = get_agent_config(agent)["base_url"]
    model_name = get_agent_config(agent)["model_name"]

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}"
    }

    payload = {
        "model": model_name,
        "messages": [
            {"role": "system", "content": system.system_prompt},
        ] + message_content,
        "response_format": {"type": "json_object"},
    }

    try:
        response_req_llm = requests.post(
            f"{base_url}/chat/completions", headers=headers, json=payload
        )

        if response_req_llm.status_code == 200:
            result = response_req_llm.json()
            return_data = result["choices"][0]["message"]
            return return_data
        else:
            print(f"Error : {response_req_llm.status_code}")
            print(response_req_llm.text)

    except Exception as e:
        print(f"에러가 발생했습니다 : {e}")

    return 0