from memory.memory import Memory
from llm.prompt.persona_prompt import system_prompt
from llm.prompt.memory_prompt import memory_system_prompt
from llm.request_llm import requests_llm
from tools import bash
from config import persona_model_name
from agent.memory import memory_agent_main
from monitor.logger import logging

import json

def persona_agent_main(persona_content):
    logging("persona에이전트가 호출받았습니다")
    persona_memory = Memory()
    persona_messages = [{"role": "system", "content": system_prompt}]
    persona_messages.append({"role": "user", "content": persona_content})

    memory_messages = [{"role": "system", "content": memory_system_prompt}]


    while True:
        response_req_persona_msg = requests_llm(persona_messages, "persona")
        logging(f"persona의 응답 : {response_req_persona_msg}")

        response_persona_content = json.loads(response_req_persona_msg.get("content"))

        persona_messages.append(response_req_persona_msg)

        persona_response_action = response_persona_content.get("action")
        persona_response_input = response_persona_content.get("input")
        print(f"{persona_model_name}-Persona-action : {persona_response_action} {persona_response_input}\n")

        if response_req_persona_msg.get("reasoning") != None or response_req_persona_msg.get("reasoning") != "":
            print(f"{persona_model_name}'s Thinks : {response_req_persona_msg.get("reasoning")}")
            logging(f"Persona가 생각함 : {response_req_persona_msg.get("reasoning")}")

        if response_req_persona_msg.get("content") != "":
            if persona_response_action == "respond":
                logging(f"Persona의 응답 : {persona_response_input}")
                return persona_response_input
                break
            elif persona_response_action == "tools":
                persona_response_tools = response_persona_content.get("tool")
                print(f"Persona use Tool : {persona_response_tools}\n")

                if persona_response_tools == "bash":

                    print(f"persona Calling Tool Bash : {persona_response_input}\n")

                    persona_response_timeout = response_persona_content.get("timeout")
                    return_result_bash_tool = bash.bash_main(persona_response_input, int(persona_response_timeout))

                    print(f"Result bash tools : {return_result_bash_tool}\n")

                    persona_messages.append({"role": "user", "content": f"[Result_bash_tool] : {return_result_bash_tool}"})
                else:
                    persona_messages.append({"role": "user", "content": f"[Result_tool_request] : Error 그런 툴은 없다 이눔아"})

            elif persona_response_action == "memory":
                print(f"{persona_model_name} - persona calling Memroy : {persona_response_action} {persona_response_input}\n")
                response_memory_agent = memory_agent_main(memory_messages, persona_response_input, persona_memory)
                persona_messages.append({"role": "user", "content": f"[memory agent result] : {response_memory_agent}"})
            else:
                print(f"Calling another action {response_req_persona_msg}\n")
