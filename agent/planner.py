# planner.py
from llm.request_llm import requests_llm
from llm.prompt.planner_prompt import system_prompt
from llm.prompt.memory_prompt import memory_system_prompt
from agent.memory import memory_agent_main
from agent.persona import persona_agent_main
from memory.memory import main_mem
from monitor.logger import logging
from web_test.client_test import put_agent_bot, read_input, get_agent_config

import json
from datetime import date
import random
import string

def main():
    planner_model_name = get_agent_config("planner")["model_name"]
    chars = string.ascii_lowercase + string.digits
    random_dir = ''.join(random.choices(chars, k=7))
    workdir = f"./workdir/{date.today()}_{random_dir}"

    logging("모의해킹 에이전트가 실행되었습니다")

    planner_messages = [{"role": "system", "content": system_prompt}]
    memory_messages = [{"role": "system", "content": memory_system_prompt}]
    current_goal_id = None

    while True:
        #user_input = input(f"{planner_model_name}> ")
        user_input = read_input(workdir)
        print(user_input)
        logging(f"유저가 Planner를 호출합니다 | User -> Planner : {user_input}")
        print("\n")

        planner_messages.append({"role": "user", "content": user_input})

        while True:
            response_req_planner_msg = requests_llm(planner_messages, "planner")
            logging(f"Planner의 응답 : {response_req_planner_msg}")

            response_planner_content = json.loads(response_req_planner_msg.get("content"))

            if response_req_planner_msg.get("reasoning") != None or response_req_planner_msg.get("reasoning") != "":
                print(f"{planner_model_name}'s Thinks : {response_req_planner_msg.get("reasoning")}")
                put_agent_bot(f"{response_req_planner_msg.get("reasoning")}", "reason")
                logging(f"Planner이 생각함 : {response_req_planner_msg.get("reasoning")}")

            if response_req_planner_msg.get("content") != "":
                planner_response_action = response_planner_content.get("action")
                planner_response_input = response_planner_content.get("input")

                if planner_response_action == "respond":
                    print(f"{planner_model_name}-Planner's Respond : {planner_response_input}\n")
                    put_agent_bot(f"{planner_response_input}\n", "respond")
                    logging(f"Planner의 응답 : {planner_response_input}")
                    break
                elif planner_response_action == "memory":
                    print(f"{planner_model_name}-Planner Calling memory : {planner_response_action} | {planner_response_input}\n")
                    put_agent_bot(f"{planner_response_input}\n", "memory")
                    logging(f"Planner가 memory 에이전트를 호출했습니다 : {planner_response_input}")
                    response_memory_agent = memory_agent_main(memory_messages, planner_response_input, main_mem, 1)
                    planner_messages.append({"role": "user", "content": f"[memory agent result] : {response_memory_agent}"})
                    logging(f"Planner의 memory 에이전트 호출 결과 : {response_memory_agent}")
                    if main_mem.branches.get("Goal"):
                        current_goal_id = max(main_mem.branches["Goal"].keys())
                elif planner_response_action == "persona":
                    print(f"{planner_model_name}-Planner Calling Persona : {planner_response_action} | {planner_response_input}\n")
                    put_agent_bot(f"{planner_response_action} | {planner_response_input}\n", "persona")
                    logging(f"Planner가 persona 에이전트를 호출했습니다 : {planner_response_input}")
                    response_persona_agent = persona_agent_main(planner_response_input, current_goal_id, workdir=workdir)
                    planner_messages.append({"role": "user", "content": f"[persona agent result] : {response_persona_agent}"})
                    logging(f"Planner의 persona 에이전트 호출 결과 : {response_persona_agent}")
                else:
                    print(f"Planner calling another action {response_req_planner_msg}\n")
                    put_agent_bot(f"{response_req_planner_msg}\n", "tool")