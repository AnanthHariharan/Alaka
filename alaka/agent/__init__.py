"""The in-app assistant: a chat that answers questions about one person's money by calling read-only tools.

tools.py   what the assistant can look at (plain functions over a scoped session, so isolation is inherited)
chat.py    one turn of the conversation: the model, the tool loop, and what gets streamed and stored
"""
