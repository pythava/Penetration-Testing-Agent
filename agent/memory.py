from llm.request_llm import requests_llm
#from llm.prompt.memory_prompt import system_prompt
from memory.memory import main_mem
from monitor.logger import logging

import json

def memory_agent_main(memory_messages, memory_req_content, sub_memory, is_it_main = 0):
    #memory_messages = [{"role": "system", "content": system_prompt}]
    memory_messages.append({"role": "user", "content": memory_req_content})

    while True:
        response_req_memory_msg = requests_llm(memory_messages, "memory")
        logging(f"Memory : {response_req_memory_msg}")

        response_memory_content = json.loads(response_req_memory_msg.get("content"))

        memory_messages.append(response_req_memory_msg)

        memory_response_action = response_memory_content.get("action")
        memory_response_input = response_memory_content.get("input")

        if memory_response_action != "respond":
            memory_response_work = response_memory_content.get("work")
            memory_response_branch = response_memory_content.get("branch")
            
            print(f"Memory-Agent use memory : {memory_response_action} | {memory_response_work} | {memory_response_branch} <- {memory_response_input}\n")
        else:
            print(f"Memory's Respond : {memory_response_input}\n")

        if memory_response_action == "respond":
            return memory_response_input
            break
        elif memory_response_action == "sub":
            if memory_response_work == "add":
                return_result_memory = sub_memory.add(memory_response_branch, memory_response_input)
            elif memory_response_work == "get":
                return_result_memory = sub_memory.get(memory_response_branch)
            elif memory_response_work == "get_all":
                return_result_memory = sub_memory.get_all()
            elif memory_response_work == "delete":
                return_result_memory = sub_memory.delete(memory_response_input)
        elif memory_response_action == "main":
            if memory_response_work == "add":
                return_result_memory = main_mem.add(memory_response_branch, memory_response_input)
            elif memory_response_work == "get":
                return_result_memory = main_mem.get(memory_response_branch)
            elif memory_response_work == "get_all":
                return_result_memory = main_mem.get_all()
            elif memory_response_work == "delete":
                return_result_memory = main_mem.delete(memory_response_input)
        elif memory_response_action == "both":
            if is_it_main != 1:
                if memory_response_work == "add":
                    return_result_memory1 = sub_memory.add(memory_response_branch, memory_response_input)
                    return_result_memory2 = main_mem.add(memory_response_branch, memory_response_input)
                elif memory_response_work == "get":
                    return_result_memory1 = sub_memory.get(memory_response_branch)    
                    return_result_memory2 = main_mem.get(memory_response_branch)
                elif memory_response_work == "get_all":
                    return_result_memory1 = sub_memory.get_all()
                    return_result_memory2 = main_mem.get_all()
                elif memory_response_work == "delete":
                    return_result_memory1 = sub_memory.delete(memory_response_input)
                    return_result_memory2 = main_mem.delete(memory_response_input)
            else:
                if memory_response_work == "add":
                    return_result_memory2 = main_mem.add(memory_response_branch, memory_response_input)
                elif memory_response_work == "get":  
                    return_result_memory2 = main_mem.get(memory_response_branch)
                elif memory_response_work == "get_all":
                    return_result_memory2 = main_mem.get_all()
                elif memory_response_work == "delete":
                    return_result_memory2 = main_mem.delete(memory_response_input)

        if memory_response_action == "both":
            if is_it_main != 1:
                memory_messages.append({"role": "user", "content": f"[action 결과]: <sub mem> : {return_result_memory1} <main mem> : {return_result_memory2}"})
            else: 
                memory_messages.append({"role": "user", "content": f"[action 결과]: both mem : {return_result_memory2}"})
        else:
            memory_messages.append({"role": "user", "content": f"[action 결과] : {return_result_memory}"})
