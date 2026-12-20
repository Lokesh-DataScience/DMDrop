# app/handlers/comment.py — match rule -> public reply (variant) + private reply with button (never the resource).
# Insert into comment_replies first; a conflict means we already replied (one DM per comment, within 7 days).
