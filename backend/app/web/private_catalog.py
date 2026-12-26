from backend.app.auth.site import request_account

def allowed(request):
    account = request_account(request)
    return bool(account and account["id"] in request.app.state.owner_ids)
