def can_do(db, user, action, event=None):
    """Version 1: free for a year, nothing is blocked.

    Later, raise HTTPException(402, "Upgrade to continue") here, based on
    user.premium_until and the action (create_event, add_contributor, remind, pdf).
    """
    return True
