from fastapi.templating import Jinja2Templates
import json

templates = Jinja2Templates(directory="templates")

def from_json(value):
    try:
        return json.loads(value)
    except Exception:
        return value

def to_json(value):
    try:
        return json.dumps(value)
    except Exception:
        return "[]"

# Register filters
templates.env.filters['from_json'] = from_json
templates.env.filters['to_json'] = to_json
