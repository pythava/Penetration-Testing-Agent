# persona.py
import uuid

from memory.memory import Memory
from llm.prompt.persona_prompt import system_prompt
from llm.prompt.memory_prompt import memory_system_prompt
from llm.request_llm import requests_llm
from tools import bash, web_fetch, python_runner
from tools.interactive_bash import *
from agent.memory import memory_agent_main
from monitor.logger import logging
from web_test.client_test import put_agent_bot, read_input, get_agent_config

import json

def persona_agent_main(persona_content, goal_id=None, persona_id=None, workdir=None):
    persona_model_name = get_agent_config("persona")["model_name"]

    if not persona_id:
        persona_id = f"{persona_model_name}-{uuid.uuid4().hex[:6]}"

    logging(f"persona에이전트가 호출받았습니다 (persona_id={persona_id})")
    persona_memory = Memory(scope="sub", goal_id=goal_id, persona_name=persona_id)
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
        print(f"{persona_id}-Persona-action : {persona_response_action} {persona_response_input}\n")

        if response_req_persona_msg.get("reasoning") != None or response_req_persona_msg.get("reasoning") != "":
            print(f"{persona_id}'s Thinks : {response_req_persona_msg.get("reasoning")}")
            put_agent_bot(f"{response_req_persona_msg.get("reasoning")}", "reason")
            logging(f"Persona가 생각함 : {response_req_persona_msg.get("reasoning")}")

        if response_req_persona_msg.get("content") != "":
            if persona_response_action == "respond":
                logging(f"Persona의 응답 : {persona_response_input}")
                return persona_response_input
                break
            elif persona_response_action == "tools":
                persona_response_tools = response_persona_content.get("tool")
                print(f"Persona use Tool : {persona_response_tools}\n")

                print(f"persona Calling Tool {persona_response_tools} : {persona_response_input}\n")
                put_agent_bot(f"{persona_response_tools} : {persona_response_input}\n", "tool")

                if persona_response_tools == "bash":
                    persona_response_timeout = response_persona_content.get("timeout")
                    return_result_bash_tool = bash.bash_main(persona_response_input, int(persona_response_timeout), workdir=workdir)

                    print(f"Result bash tools : {return_result_bash_tool}\n")
                    put_agent_bot(f"{return_result_bash_tool}\n", "tool")
                    logging(f"Bash Tool result : {return_result_bash_tool}")

                    persona_messages.append({"role": "user", "content": f"[Result_bash_tool] : {return_result_bash_tool}"})

                elif persona_response_tools == "webfetch":
                    persona_response_network_include = response_persona_content.get("network")
                    if persona_response_network_include != None:
                        persona_response_network_include_bool = True if persona_response_network_include.lower() == "true" else False
                    else:
                        persona_response_network_include_bool = False

                    return_result_webfetch_tool = web_fetch.web_fetch_main(persona_response_input, persona_response_network_include_bool)

                    print(f"Result web_fetch tools : {return_result_webfetch_tool}\n")
                    put_agent_bot(f"{return_result_webfetch_tool}\n", "tool")
                    logging(f"Web_fetch Tool result : {return_result_webfetch_tool}")

                    persona_messages.append({"role": "user", "content": f"[Result_bash_tool] : {return_result_webfetch_tool}"})

                elif persona_response_tools == "python_run":
                    persona_response_timeout = response_persona_content.get("timeout")
                    return_result_python_run_tool = python_runner.run_python(persona_response_input, int(persona_response_timeout))
                    persona_messages.append({"role": "user", "content": f"[Result_python_runner] : {return_result_python_run_tool}"})

                    print(f"Result python_runner tools : {return_result_python_run_tool}\n")
                    put_agent_bot(f"{return_result_python_run_tool}\n", "tool")
                    logging(f"Python_run Tool result : {return_result_python_run_tool}")

                elif persona_response_tools == "interactive_shell":
                    if not status_shell(persona_id):
                        start_shell(persona_id)
                    send_stdin(persona_id, persona_response_input)
                    return_result_interactive_shell = recv_stdout(persona_id)
                    persona_messages.append({"role": "user", "content": f"[Result_interactive_shell] : {return_result_interactive_shell}"})

                    print(f"Result interactive_shell tools : {return_result_interactive_shell}")
                    put_agent_bot(f"{return_result_interactive_shell}\n", "tool")
                    logging(f"Interactive_shell Tool result : {return_result_interactive_shell}")

                else:
                    persona_messages.append({"role": "user", "content": f"[Result_tool_request] : Error 그런 툴은 없다 이눔아"})

            elif persona_response_action == "memory":
                print(f"{persona_id} - persona calling Memroy : {persona_response_action} {persona_response_input}\n")
                put_agent_bot(f"{persona_response_action} {persona_response_input}\n", "memory")
                response_memory_agent = memory_agent_main(memory_messages, persona_response_input, persona_memory)
                persona_messages.append({"role": "user", "content": f"[memory agent result] : {response_memory_agent}"})

            elif persona_response_action == "persona":
                print(f"{persona_id} - persona calling child persona")
                put_agent_bot(f"{persona_response_action} | {persona_response_input}\n", "persona")
                logging(f"{persona_id}가 하위 persona를 호출했습니다")
                response_child_persona_agent = persona_agent_main(persona_response_input)
                persona_messages.append({"role": "user", "content": f"[child persona result] : {response_child_persona_agent}"})
                logging(f"{persona_id}의 Child Perona 호출 결과 : {response_child_persona_agent}")

            else:
                print(f"Calling another action {response_req_persona_msg}\n")