"""Small JSON/HTTP facade for Power Platform and other integrations."""

import os
import hmac
import xml.etree.ElementTree as ET
from datetime import date, timedelta

from flask import Flask, jsonify, request

from .client import BlueFolderClient
from .exceptions import BlueFolderError, BlueFolderQueryError
from .service_requests import SUPPORTED_DATE_FIELDS
from .service_request_evidence import EvidenceError, summarize_service_request, verified_contact_for_sr


def create_app(client_factory=BlueFolderClient):
    """Create the ARCoM BlueFolder JSON facade."""
    app = Flask(__name__)

    def _authorized() -> bool:
        expected = os.getenv("ARCOM_WRAPPER_API_KEY")
        if not expected:
            return True
        return request.headers.get("X-ARCOM-API-Key") == expected

    @app.before_request
    def require_wrapper_key():
        if request.path == "/health":
            return None
        # The exact PII endpoint enforces its own stronger, separate key.
        # No other route accepts that key in place of the wrapper key.
        if request.endpoint == "service_request_verified_contact":
            return None
        if not _authorized():
            return jsonify({"error": "unauthorized"}), 401
        return None

    @app.get("/health")
    def health():
        # Header-only capability marker: keep the existing JSON contract unchanged.
        response = jsonify({"status": "ok"})
        response.headers["X-ARCOM-Connector-Revision"] = "contact-evidence-v3"
        return response

    @app.get("/users")
    def users():
        try:
            active_only = request.args.get("activeOnly", "false").lower() in {"1", "true", "yes"}
            list_type = request.args.get("listType", "basic").strip().lower()
            if list_type not in {"basic", "full"}:
                return jsonify({"error": "listType must be 'basic' or 'full'"}), 400
            client = client_factory()
            rows = (
                client.users.list_active(list_type=list_type)
                if active_only
                else client.users.list_all(list_type=list_type)
            )
            return jsonify({"users": rows})
        except (BlueFolderError, ValueError) as exc:
            return jsonify({"error": str(exc)}), 502

    @app.get("/service-requests")
    def list_service_requests():
        """List service requests created (or updated on a supported date field) in a bounded window."""
        start_raw = request.args.get("startDate", "")
        end_raw = request.args.get("endDate", "")
        date_field = request.args.get("dateField", "dateTimeCreated")
        status = request.args.get("status")

        try:
            start = date.fromisoformat(start_raw)
            end = date.fromisoformat(end_raw)
        except ValueError:
            return jsonify({"error": "startDate and endDate must use YYYY-MM-DD"}), 400

        if end < start:
            return jsonify({"error": "endDate must not precede startDate"}), 400
        if end - start > timedelta(days=30):
            return jsonify({"error": "date range must be 31 days or fewer"}), 400
        if date_field not in SUPPORTED_DATE_FIELDS:
            return jsonify({"error": "unsupported dateField", "supportedDateFields": sorted(SUPPORTED_DATE_FIELDS)}), 400

        # BlueFolder expects local date/time strings rather than ISO calendar dates.
        bf_start = f"{start:%m-%d-%Y} 12:00 AM"
        bf_end = f"{end:%m-%d-%Y} 11:59 PM"
        try:
            client = client_factory()
            rows, filters_applied = client.service_requests.list_for_range_with_filters(
                start_date=bf_start,
                end_date=bf_end,
                date_field=date_field,
                status=status or None,
            )
            return jsonify({
                "startDate": start_raw,
                "endDate": end_raw,
                "dateField": date_field,
                "serviceRequests": rows,
                "filtersApplied": filters_applied,
            })
        except BlueFolderQueryError as exc:
            return jsonify({"error": str(exc), "upstreamError": exc.diagnostics}), 400
        except ValueError:
            return jsonify({"error": "Invalid service request list query"}), 400
        except BlueFolderError as exc:
            return jsonify({"error": "BlueFolder service request list failed",
                            "upstreamError": getattr(exc, "diagnostics", {})}), 502

    @app.get("/service-requests/<int:service_request_id>")
    def service_request(service_request_id):
        try:
            client = client_factory()
            xml_response = client.service_requests.get_by_id(service_request_id)
            sr = xml_response.find(".//serviceRequest")
            if sr is None and xml_response.tag == "serviceRequest":
                sr = xml_response
            if sr is None:
                return jsonify({"error": "service request not found"}), 404
            return jsonify({"serviceRequest": client.service_requests._parse_service_request(sr)})
        except (BlueFolderError, ValueError) as exc:
            return jsonify({"error": str(exc)}), 502

    @app.get("/service-requests/<int:service_request_id>/contact-assignment-evidence")
    def service_request_contact_assignment_evidence(service_request_id):
        """One existing SR; diagnostic output excludes raw contact and history data."""
        expected = os.getenv("ARCOM_WRAPPER_API_KEY")
        if not expected:
            return jsonify({"error": "evidence route requires configured wrapper authentication"}), 503
        supplied = request.headers.get("X-ARCOM-API-Key", "")
        if not hmac.compare_digest(supplied.encode(), expected.encode()):
            return jsonify({"error": "unauthorized"}), 401
        if not 0 < service_request_id <= 2147483647:
            return jsonify({"error": "invalid service request identifier"}), 400
        if request.args:
            return jsonify({"error": "evidence route does not accept query parameters"}), 400
        try:
            raw = client_factory().service_requests.get_by_id(service_request_id)
            result = summarize_service_request(raw, str(service_request_id))
            response = jsonify(result)
            response.headers["Cache-Control"] = "no-store"
            return response
        except (BlueFolderError, EvidenceError, ValueError):
            return jsonify({"error": "source evidence could not be verified"}), 502

    @app.get("/service-requests/<int:service_request_id>/verified-contact")
    def service_request_verified_contact(service_request_id):
        """Opt-in internal restricted PII route; existing general SR response is unchanged."""
        def reply(payload, status):
            response = jsonify(payload)
            response.status_code = status
            response.headers["Cache-Control"] = "no-store"
            response.headers["Pragma"] = "no-cache"
            return response

        wrapper_key = os.getenv("ARCOM_WRAPPER_API_KEY", "")
        expected = os.getenv("ARCOM_VERIFIED_CONTACT_API_KEY", "")
        # Require a distinct dedicated secret; the shared connector key can never
        # authorize contact PII, even if the feature flag is set accidentally.
        if (not wrapper_key or len(expected) < 32
                or not expected.isascii()
                or hmac.compare_digest(expected.encode(), wrapper_key.encode())):
            return reply({"error": "verified contact authentication unavailable"}, 503)
        supplied = request.headers.get("X-ARCOM-API-Key", "")
        if not hmac.compare_digest(supplied.encode(), expected.encode()):
            return reply({"error": "unauthorized"}, 401)
        if os.getenv("ARCOM_ENABLE_VERIFIED_CONTACT") != "true":
            return reply({"error": "verified contact route disabled"}, 403)
        if not 0 < service_request_id <= 2147483647 or request.args:
            return reply({"error": "invalid verified contact request"}, 400)
        try:
            raw = client_factory().service_requests.get_by_id(service_request_id)
            return reply(verified_contact_for_sr(raw, str(service_request_id)), 200)
        except (BlueFolderError, EvidenceError, ValueError):
            return reply({"error": "verified contact unavailable"}, 502)

    @app.get("/customer-locations/<location_id>")
    def customer_location(location_id):
        """Read one location, including its original BlueFolder zone text."""
        if not location_id.isascii() or not location_id.isdecimal():
            return jsonify({"error": "locationId must be a positive integer"}), 400
        try:
            parsed_location_id = int(location_id)
        except ValueError:
            return jsonify({"error": "locationId must be a positive integer"}), 400
        if parsed_location_id <= 0:
            return jsonify({"error": "locationId must be a positive integer"}), 400
        try:
            client = client_factory()
            location = client.customer_locations.get_location(parsed_location_id)
            if not location:
                return jsonify({"error": "customer location not found"}), 404
            return jsonify({"customerLocation": location})
        except (BlueFolderError, ValueError):
            return jsonify({"error": "BlueFolder customer location retrieval failed"}), 502

    @app.get("/items/<int:item_id>")
    def item(item_id):
        try:
            client = client_factory()
            xml_response = client.items.get(item_id)

            item_node = xml_response.find(".//item")
            if item_node is None and xml_response.tag == "item":
                item_node = xml_response
            if item_node is None:
                return jsonify({"error": "item not found"}), 404

            def first_text(*names):
                for name in names:
                    value = item_node.findtext(name)
                    if value is not None:
                        return value
                return None

            return jsonify({
                "item": {
                    "id": first_text("itemId", "id"),
                    "itemNo": first_text("itemNo"),
                    "description": first_text("description", "itemDescription"),
                    "manufacturerItemNo": first_text("manufacturerItemNo", "mfrItemNo"),
                    "manufacturerDescription": first_text("manufacturerDescription", "mfrDescription"),
                    "manufacturerName": first_text("manufacturerName", "mfrName"),
                    "cost": first_text("cost", "unitCost"),
                    "price": first_text("price", "unitPrice"),
                }
            })
        except (BlueFolderError, ValueError) as exc:
            return jsonify({"error": str(exc)}), 502

    @app.get("/service-requests/<int:service_request_id>/materials")
    def service_request_materials(service_request_id):
        try:
            client = client_factory()
            xml_response = client.service_requests.get_by_id(service_request_id)
            sr = xml_response.find(".//serviceRequest")
            if sr is None and xml_response.tag == "serviceRequest":
                sr = xml_response
            if sr is None:
                return jsonify({"error": "service request not found"}), 404

            rows = []
            material_nodes = sr.findall("./materials/materialsItem")
            if not material_nodes:
                material_nodes = sr.findall(".//materials/materialsItem")

            for material in material_nodes:
                raw_comment = material.findtext("comment") or ""
                normalized_comment = raw_comment.replace("\r\n", "\n").replace("\r", "\n")
                comment_lines = normalized_comment.split("\n")
                part_number = comment_lines[0].strip() if comment_lines else ""
                part_description = "\n".join(comment_lines[1:]).strip()
                billable_text = (
                    material.findtext("isBillable")
                    or material.findtext("billable")
                    or ""
                ).strip().lower()
                rows.append({
                    "id": material.findtext("materialId") or material.findtext("id"),
                    "itemId": material.findtext("itemId"),
                    "itemName": material.findtext("itemName"),
                    "comment": raw_comment,
                    "partNumber": part_number or None,
                    "partDescription": part_description or None,
                    "billingStatus": material.findtext("billingStatus"),
                    "description": material.findtext("itemDescription") or material.findtext("description"),
                    "quantity": material.findtext("itemQuantity") or material.findtext("quantity"),
                    "unitPrice": material.findtext("itemUnitPrice") or material.findtext("unitPrice"),
                    "total": material.findtext("totalPrice") or material.findtext("totalprice") or material.findtext("total"),
                    "isBillable": billable_text in {"1", "true", "yes", "y"},
                })

            return jsonify({
                "serviceRequestId": str(service_request_id),
                "materials": rows,
            })
        except (BlueFolderError, ValueError) as exc:
            return jsonify({"error": str(exc)}), 502

    @app.get("/service-requests/<int:service_request_id>/materials/debug")
    def service_request_materials_debug(service_request_id):
        """Return direct fields present in each BlueFolder materialsItem."""
        try:
            client = client_factory()
            xml_response = client.service_requests.get_by_id(service_request_id)
            sr = xml_response.find(".//serviceRequest")
            if sr is None and xml_response.tag == "serviceRequest":
                sr = xml_response
            if sr is None:
                return jsonify({"error": "service request not found"}), 404

            material_nodes = sr.findall("./materials/materialsItem")
            if not material_nodes:
                material_nodes = sr.findall(".//materials/materialsItem")

            rows = []
            for material in material_nodes:
                fields = {}
                for child in material:
                    value = child.text if child.text is not None else ""
                    if child.tag in fields:
                        existing = fields[child.tag]
                        if not isinstance(existing, list):
                            fields[child.tag] = [existing]
                        fields[child.tag].append(value)
                    else:
                        fields[child.tag] = value
                rows.append(fields)

            return jsonify({"serviceRequestId": str(service_request_id), "materials": rows})
        except (BlueFolderError, ValueError) as exc:
            return jsonify({"error": str(exc)}), 502

    @app.get("/assignments")
    def assignments():
        user_id = request.args.get("userId", type=int)
        day = request.args.get("date")
        start_date = request.args.get("startDate")
        end_date = request.args.get("endDate")

        if not user_id:
            return jsonify({"error": "userId is required and must be a positive integer"}), 400

        if day:
            try:
                parsed = date.fromisoformat(day)
            except ValueError:
                return jsonify({"error": "date must use YYYY-MM-DD"}), 400
            bf_day = parsed.strftime("%Y.%m.%d")
            start_date = f"{bf_day} 12:00 AM"
            end_date = f"{bf_day} 11:59 PM"
        elif not (start_date and end_date):
            return jsonify({"error": "provide date=YYYY-MM-DD or both startDate and endDate"}), 400

        try:
            client = client_factory()
            rows = client.assignments.list_for_user_range(
                user_id=user_id,
                start_date=start_date,
                end_date=end_date,
                date_range_type="scheduled",
            )
            return jsonify({
                "userId": user_id,
                "startDate": start_date,
                "endDate": end_date,
                "assignments": rows,
            })
        except (BlueFolderError, ValueError) as exc:
            return jsonify({"error": str(exc)}), 502

    return app


app = create_app()


