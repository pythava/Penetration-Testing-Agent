from datetime import datetime

def logging(log_contents):
    filename = f"./log-{datetime.now().month}{datetime.now().day}{datetime.now().hour}.txt"
    
    with open(filename, "a", encoding="utf-8") as f:
        f.write(f"[{datetime.now().strftime("%Y-%m-%d %H:%M:%S")}]  {log_contents + "\n"}")
