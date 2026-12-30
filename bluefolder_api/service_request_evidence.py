"""Read-only extraction from the documented single service-request response.

No customer enumeration, external writes or guessed visit dates.
"""
import re
from datetime import datetime
from xml.etree import ElementTree as ET

PHONE = re.compile(r"[+()0-9 .-]{7,30}", re.ASCII)
ID = re.compile(r"[1-9][0-9]*", re.ASCII)


class EvidenceError(ValueError):
    """Upstream identity, response completeness or shape cannot be verified."""


def _single_text(node, tag):
    rows = node.findall(tag)
    if len(rows) > 1:
        raise EvidenceError("duplicate source field")
    return (rows[0].text or "").strip() if rows else ""


def _valid_id(value):
    return bool(ID.fullmatch(value or ""))


def _phone(value):
    if not PHONE.fullmatch(value):
        return None
    # Only accept a simple dialable value, not extensions or malformed signs.
    if value.count("+") > 1 or ("+" in value and not value.startswith("+")):
        return None
    if value.count("(") != value.count(")") or value.count("(") > 1 or (")" in value and value.index(")") < value.index("(")):
        return None
    digits = "".join(c for c in value if c.isdigit())
    return digits if 7 <= len(digits) <= 15 and len(set(digits)) > 1 else None


def _time(value):
    if not value or ("T" not in value and " " not in value):
        return False
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
        return True
    except ValueError:
        for fmt in ("%Y.%m.%d %I:%M %p", "%m-%d-%Y %I:%M %p"):
            try:
                datetime.strptime(value, fmt)
                return True
            except ValueError:
                pass
    return False


def summarize_service_request(root: ET.Element, request_id: str, *, include_candidate=False):
    """Validate one response and return minimal evidence, not authoritative app fields."""
    if not _valid_id(request_id) or not isinstance(root, ET.Element):
        raise EvidenceError("invalid request")
    if root.tag != "response" or root.get("status") != "ok":
        raise EvidenceError("source response not verified")
    results = root.findall("result")
    if len(results) > 1 or (results and results[0].get("status") != "ok"):
        raise EvidenceError("source response incomplete")
    if root.get("streamed") == "true" and not results:
        raise EvidenceError("source response incomplete")
    requests = root.findall("serviceRequest")
    if len(requests) != 1:
        raise EvidenceError("expected exactly one service request")
    sr = requests[0]
    if _single_text(sr, "serviceRequestId") != request_id:
        raise EvidenceError("wrong service request")
    contact_id = _single_text(sr, "customerContactId")
    customer_id = _single_text(sr, "customerId")
    phone = _single_text(sr, "customerContactPhone")
    mobile = _single_text(sr, "customerContactPhoneMobile")
    phones = [(value, _phone(value)) for value in (phone, mobile) if value]
    valid = [(raw, normalized) for raw, normalized in phones if normalized]
    canonical = {normalized for raw, normalized in valid}
    verified_contact = _valid_id(customer_id) and _valid_id(contact_id)
    if not verified_contact:
        phone_status = "UnverifiedContact"
    elif not phones:
        phone_status = "Absent"
    elif len(valid) != len(phones):
        phone_status = "InvalidPhoneNeedsReview"
    elif len(canonical) > 1:
        phone_status = "MultipleDistinctNeedsReview"
    else:
        phone_status = "SingleCandidate"

    containers = sr.findall("assignments")
    assignment_status = "Verified"
    count = completed = completed_with_time = incomplete = 0
    if len(containers) != 1:
        assignment_status = "AssignmentEnvelopeMissingOrAmbiguous"
    else:
        nodes = containers[0].findall("assignment")
        if len(nodes) > 500 or len(nodes) != len(list(containers[0])):
            assignment_status = "AssignmentShapeNeedsReview"
        else:
            ids = []
            for node in nodes:
                ids.append(_single_text(node, "assignmentId"))
                is_complete = _single_text(node, "isComplete").lower()
                completion = _single_text(node, "dateTimeCompleted")
                if is_complete in {"1", "true"}:
                    completed += 1
                    if _time(completion):
                        completed_with_time += 1
                elif is_complete in {"0", "false"}:
                    incomplete += 1
                    if completion:
                        assignment_status = "AssignmentCompletionNeedsReview"
                else:
                    assignment_status = "AssignmentCompletionNeedsReview"
            if any(not _valid_id(i) for i in ids) or len(set(ids)) != len(ids):
                assignment_status = "AssignmentIdentityNeedsReview"
            if completed != completed_with_time:
                assignment_status = "AssignmentCompletionNeedsReview"
            count = len(nodes)
    if assignment_status != "Verified":
        count = completed = completed_with_time = incomplete = None

    result = {
        "serviceRequestId": request_id,
        "sourceStatus": "Verified",
        "contactStatus": phone_status,
        "contactIdentityPresent": bool(verified_contact),
        "phonePresent": bool(phone),
        "mobilePresent": bool(mobile),
        "validDistinctPhoneCount": len(canonical),
        "assignmentStatus": assignment_status,
        "assignmentCount": count,
        "completedAssignmentCount": completed,
        "completedWithTimestampCount": completed_with_time,
        "incompleteAssignmentCount": incomplete,
        "firstTripVerified": False,
    }
    if include_candidate and phone_status == "SingleCandidate":
        result["phoneCandidate"] = valid[0][0]
        result["phoneSource"] = "serviceRequestContactPhone" if phone and _phone(phone) else "serviceRequestContactMobile"
    return result


def verified_contact_for_sr(root: ET.Element, request_id: str):
    """Minimal exact-SR candidate. No location or arbitrary customer fallback."""
    evidence = summarize_service_request(root, request_id, include_candidate=True)
    return {
        "serviceRequestId": request_id,
        "sourceStatus": evidence["sourceStatus"],
        "contactStatus": evidence["contactStatus"],
        "phoneCandidate": evidence.get("phoneCandidate"),
        "phoneSource": evidence.get("phoneSource"),
    }
