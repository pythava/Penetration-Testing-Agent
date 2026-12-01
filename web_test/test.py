import time
from client_test import put_agent_bot, read_input

while True:
    user_msg = read_input()
    print(user_msg)
    put_agent_bot(f"hello this time is {time.time()}")