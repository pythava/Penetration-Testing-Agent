# Penetration-Testing-Agent

> AI-assisted penetration testing and security assessment automation agent.

---

## ⚠️ Disclaimer (Disclaimer and Scope of Use)

This tool is developed strictly for **educational purposes, authorized security research, and approved penetration testing**.  
Unauthorized use of this tool against targets without prior explicit permission is illegal. The author assumes no liability and is not responsible for any misuse or damage caused by this program.

#### This is a penetration testing tool in which an autonomous agent iteratively simulates attacks to identify vulnerabilities in target systems.
---

## 🔧 How It Works
1. **Goal & Target Assignment:** The user provides an objective and a target to the **Planner**.
2. **Strategic Direction:** The **Planner** evaluates the current context, determines the appropriate penetration testing direction, and delegates concrete tasks to the **Persona** agent.
3. **Tool Execution:** The **Persona** agent executes security tools to accomplish the assigned task and achieve the planner's objective.
4. **Independent Memory:** Both the **Planner** and **Persona** maintain their own separate memor



---

## 📸 Demo / Architecture

### Interactive console mode
![Demo Screenshot](./assets/demo-console.png)

### Web-based interactive
![Demo Screenshot](./assets/demo-web1.png)

![Demo Screenshot](./assets/demo-web2.png)

---

## 📂 Project Structure

```text
Penetration-Testing-Agent/
├── assets/
├── llm/        # Call Agent
│   └── prompt/ # Agent's prompt
├── memory/     # Agent memory modules
├── monitor/    # Monitoring and web-related modules
├── tools/      # Tools used by the agent
├── web_test/   # web manage
├── config.py   # config file
├── LICENSE
├── main.py     # python main start point
├── test.py     # Test scripts for upcoming features and tools
├── TODO.txt    # Logs of completed work and upcoming tasks
└── README.md
```

## ❗ Things to know
**⚠️ Notice & Environment Recommendation**
> - This tool is currently **under active development** and is still incomplete—many features may be unstable or missing.
> - Running this tool on **Kali Linux** is **strongly recommended** for full tool compatibility.