import requests
from config import *
from llm.prompt import system

def requests_llm(message_content, agent):

    if agent == "planner":
        api_key = planner_api_key
        model_name = planner_model_name
        base_url = planner_base_url
    elif agent == "memory":
        api_key = memory_api_key
        model_name = memory_model_name
        base_url = memory_base_url
    elif agent == "persona":
        api_key = persona_api_key
        model_name = persona_model_name
        base_url = persona_base_url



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