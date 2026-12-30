"""BlueFolder service request listing helpers."""

import logging
from .diagnostics import error_details
from .exceptions import BlueFolderQueryError

import xml.etree.ElementTree as ET
from .base import BlueFolderBase


SUPPORTED_DATE_FIELDS = frozenset(
    {
        "dateTimeCreated",
        "dateTimeClosed",
        "dateTimeScheduled",
        "statusLastUpdated",
    }
)


class BlueFolderServiceRequests(BlueFolderBase):
    """
    BlueFolder Service Requests API interface.

    Handles retrieval of Service Requests from the BlueFolder API, including
    filtering by assigned user, date range, and date field type.

    This class provides helper methods for:
      • Listing all service requests for a user within a time window.
      • Listing all service requests in a global date range.
      • Fetching a single service request by ID.

    Example
    -------
        >>> from bluefolder_api.client import BlueFolderClient
        >>> bf = BlueFolderClient()
        >>> srs = bf.service_requests.list_for_user_range(33538043, "2025.11.07 12:00 AM", "2025.11.07 11:59 PM")
        >>> print(srs)
    """

    def __init__(self, client=None):
        """
        Initialize the BlueFolderServiceRequests API handler.

        Parameters
        ----------
        client : BlueFolderClient, optional
            Shared client instance containing base_url, API key, and session.
        """
        super().__init__("serviceRequests", client=client)

    # -------------------------------------------------------------------------
    # CREATE / UPDATE / DELETE
    # -------------------------------------------------------------------------
    def add(self, **fields):
        """
        Create a new Service Request.

        Accepts arbitrary keyword args mapped to XML elements inside
        <serviceRequestAdd>. Examples include description, customerId,
        customerLocationId, priority, status, dueDate, externalId, etc.

        Special handling:
        - customFields: dict of {name: value}
        - equipmentToService: iterable of equipmentId values
        """
        root = ET.Element("request")
        sr_add = ET.SubElement(root, "serviceRequestAdd")
        self._populate_common_fields(sr_add, fields)
        xml_data = ET.tostring(root, encoding="utf-8", method="xml")
        return self._post("add", xml_data=xml_data)

    def edit(
        self,
        service_request_id: int | None = None,
        external_id: str | None = None,
        **fields,
    ):
        """
        Update an existing Service Request by id or externalId.

        Required: service_request_id or external_id.
        Special handling matches `add()`.
        """
        if not service_request_id and not external_id:
            raise ValueError("service_request_id or external_id is required")

        root = ET.Element("request")
        sr_edit = ET.SubElement(root, "serviceRequestEdit")
        if service_request_id:
            ET.SubElement(sr_edit, "serviceRequestId").text = str(service_request_id)
        if external_id:
            ET.SubElement(sr_edit, "externalId").text = external_id
        self._populate_common_fields(sr_edit, fields)
        xml_data = ET.tostring(root, encoding="utf-8", method="xml")
        return self._post("edit", xml_data=xml_data)

    def delete(
        self, service_request_id: int | None = None, external_id: str | None = None
    ):
        """Delete a Service Request by id or externalId."""
        if not service_request_id and not external_id:
            raise ValueError("service_request_id or external_id is required")
        root = ET.Element("request")
        sr_del = ET.SubElement(root, "serviceRequestDelete")
        if service_request_id:
            ET.SubElement(sr_del, "serviceRequestId").text = str(service_request_id)
        if external_id:
            ET.SubElement(sr_del, "externalId").text = external_id
        xml_data = ET.tostring(root, encoding="utf-8", method="xml")
        return self._post("delete", xml_data=xml_data)

    # -------------------------------------------------------------------------
    # LIST METHODS
    # -------------------------------------------------------------------------
    def list_for_user_range(
        self,
        user_id: int,
        start_date: str,
        end_date: str,
        date_range_type: str = "dateTimeCreated",
    ):
        """
        Retrieve a list of Service Requests assigned to a specific user within a date range.

        Constructs and posts an XML request to:
            /api/2.0/serviceRequests/list.aspx

        Parameters
        ----------
        user_id : int
            BlueFolder user ID whose assigned service requests should be returned.
        start_date : str
            Start date/time of the query range (e.g. "2025.11.07 12:00 AM").
        end_date : str
            End date/time of the query range (e.g. "2025.11.07 11:59 PM").
        date_range_type : str, optional
            Specifies which date field to filter by. Valid values include:
                - "dateTimeCreated"
                - "dateTimeClosed"
                - "dateTimeScheduled" (if supported by your tenant)

        Returns
        -------
        list[dict]
            List of service request dictionaries containing:
                - id (str)
                - subject (str)
                - customerId (str)
                - address, city, state, zip
                - start, end
                - userIds (list[str])
        """
        user_id = self._validate_positive_id(user_id, "user_id")
        start_date = self._validate_required_text(start_date, "start_date")
        end_date = self._validate_required_text(end_date, "end_date")
        date_range_type = self._validate_date_field(date_range_type, "date_range_type")

        root = ET.Element("request")
        sr_list = ET.SubElement(root, "serviceRequestList")

        # Filter by assigned user
        assigned_to = ET.SubElement(sr_list, "assignedTo")
        ET.SubElement(assigned_to, "userId").text = str(user_id)

        # Use <dateRange> with dateField attribute
        date_range = ET.SubElement(sr_list, "dateRange", {"dateField": date_range_type})
        # Ensure values are strings before serializing XML (avoid TypeError when ints are passed)
        ET.SubElement(date_range, "dateRangeStart").text = str(start_date)
        ET.SubElement(date_range, "dateRangeEnd").text = str(end_date)

        xml_data = ET.tostring(root, encoding="utf-8", method="xml")

        xml_response = self._post("list", xml_data=xml_data)
        requests = []

        for sr in xml_response.findall(".//serviceRequest"):
            requests.append(self._parse_service_request(sr))
        return requests

    # -------------------------------------------------------------------------
    def list_for_range(
        self,
        start_date: str,
        end_date: str,
        date_field: str = "dateTimeCreated",
        status: str | None = None,
    ):
        """List service requests using BlueFolder's documented list.aspx contract.

        Dates are supplied in BlueFolder's MM-DD-YYYY HH:MM AM/PM format.
        The legacy user-filtered helper is intentionally left unchanged.
        """
        rows, _ = self.list_for_range_with_filters(
            start_date=start_date,
            end_date=end_date,
            date_field=date_field,
            status=status,
        )
        return rows

    @staticmethod
    def _raise_list_error(root, message):
        details = error_details(root)
        logging.getLogger(__name__).warning(message, extra={"bluefolder_error": details})
        raise BlueFolderQueryError(message, diagnostics=details)

    def list_for_range_with_filters(
        self,
        start_date: str,
        end_date: str,
        date_field: str = "dateTimeCreated",
        status: str | None = None,
    ):
        """Return (rows, applied_filters) to aid validation of date-range queries."""
        start_date = self._validate_required_text(start_date, "start_date")
        end_date = self._validate_required_text(end_date, "end_date")
        date_field = self._validate_date_field(date_field, "date_field")
        if date_field not in {"dateTimeCreated", "dateTimeClosed"}:
            raise ValueError("service request list supports dateTimeCreated or dateTimeClosed")
        status = self._validate_optional_text(status, "status")

        root = ET.Element("request")
        sr_list = ET.SubElement(root, "serviceRequestList")
        ET.SubElement(sr_list, "listType").text = "basic"
        date_range = ET.SubElement(sr_list, "dateRange", {"dateField": date_field})
        ET.SubElement(date_range, "startDate").text = start_date
        ET.SubElement(date_range, "endDate").text = end_date
        if status:
            ET.SubElement(sr_list, "status").text = status

        xml_response = self._post("list", xml_data=ET.tostring(root, encoding="utf-8"))
        result = xml_response.find("./result")
        failed = xml_response.get("status") == "fail" or (
            result is not None and result.get("status") == "fail"
        )
        if failed:
            # A filtered empty list can arrive as an application-level 404.
            # Never confuse that with an HTTP 404 or assume every 404 is empty.
            details = error_details(xml_response)
            if status and status.casefold() == "open" and details.get("code") == "404":
                check_rows, check_filters = self.list_for_range_with_filters(
                    start_date=start_date,
                    end_date=end_date,
                    date_field=date_field,
                    status=None,
                )
                if all(
                    str(row.get("statusName") or row.get("status") or "").strip().casefold() == "closed"
                    for row in check_rows
                ):
                    return [], check_filters
            message = ("BlueFolder rejected the service request list query"
                       if xml_response.get("status") == "fail"
                       else "BlueFolder service request list stream failed")
            self._raise_list_error(xml_response, message)

        rows = [
            self._parse_service_request(sr)
            for sr in xml_response.findall("./serviceRequestList/serviceRequest")
        ]
        applied = xml_response.find("./filtersApplied/dateRange")
        filters = None
        if applied is not None:
            filters = {
                "dateField": applied.get("dateField"),
                "wasDefaulted": applied.get("wasDefaulted") == "true",
                "startDate": applied.findtext("startDate"),
                "endDate": applied.findtext("endDate"),
            }
        return rows, filters

    # -------------------------------------------------------------------------
    def list_for_status_range(
        self,
        *,
        status: str,
        start_date: str,
        end_date: str,
        date_field: str = "dateTimeCreated",
    ):
        """
        Retrieve Service Requests for one bounded date window and one status.

        This is intentionally a bounded helper. Callers that need multiple
        statuses should iterate known statuses and commit each window
        independently instead of requesting full history at once.
        """
        return self.list_for_range(
            start_date=start_date,
            end_date=end_date,
            date_field=date_field,
            status=status,
        )

    # -------------------------------------------------------------------------
    def get_by_id(self, sr_id: int):
        """
        Retrieve a single Service Request by ID.

        Constructs and posts an XML request to:
            /api/2.0/serviceRequests/get.aspx

        Parameters
        ----------
        sr_id : int
            The numeric Service Request ID to retrieve.

        Returns
        -------
        xml.etree.ElementTree.Element
            Parsed XML response for the requested service request.
        """
        sr_id = self._validate_positive_id(sr_id, "sr_id")
        root = ET.Element("request")
        ET.SubElement(root, "serviceRequestId").text = str(sr_id)

        xml_data = ET.tostring(root, encoding="utf-8", method="xml")
        return self._post("get", xml_data=xml_data)

    def get_history(self, service_request_id: int):
        """Retrieve the history for a Service Request."""
        service_request_id = self._validate_positive_id(service_request_id, "service_request_id")
        root = ET.Element("request")
        sr_hist = ET.SubElement(root, "serviceRequestHistory")
        ET.SubElement(sr_hist, "serviceRequestId").text = str(service_request_id)
        xml_data = ET.tostring(root, encoding="utf-8", method="xml")
        return self._post("getHistory", xml_data=xml_data)

    # -------------------------------------------------------------------------
    # ASSIGNMENT OPERATIONS
    # -------------------------------------------------------------------------
    def add_assignment(
        self,
        service_request_id: int,
        assignee_user_ids: list[int] | tuple[int, ...],
        start_date: str | None = None,
        end_date: str | None = None,
        all_day_event: bool | None = None,
        assignment_comment: str | None = None,
    ):
        """Add an assignment to a Service Request."""
        service_request_id = self._validate_positive_id(service_request_id, "service_request_id")
        assignee_user_ids = [self._validate_positive_id(uid, "assignee_user_id") for uid in assignee_user_ids]
        if not assignee_user_ids:
            raise ValueError("at least one assignee_user_id is required")
        root = ET.Element("request")
        sr_add = ET.SubElement(root, "serviceRequestAssignmentAdd")
        ET.SubElement(sr_add, "serviceRequestId").text = str(service_request_id)
        if start_date:
            ET.SubElement(sr_add, "startDate").text = start_date
        if end_date:
            ET.SubElement(sr_add, "endDate").text = end_date
        if all_day_event is not None:
            ET.SubElement(sr_add, "allDayEvent").text = str(all_day_event).lower()
        if assignment_comment:
            ET.SubElement(sr_add, "assignmentComment").text = assignment_comment
        assignees = ET.SubElement(sr_add, "assignedTo")
        for uid in assignee_user_ids:
            ET.SubElement(assignees, "userId").text = str(uid)
        xml_data = ET.tostring(root, encoding="utf-8", method="xml")
        return self._post("addAssignment", xml_data=xml_data)

    def edit_assignment(self, assignment_id: int, **fields):
        """
        Edit an existing assignment. Supports startDate, endDate,
        allDayEvent, assignmentComment, assigneeUserIds (list[int]).
        """
        assignment_id = self._validate_positive_id(assignment_id, "assignment_id")
        root = ET.Element("request")
        sr_edit = ET.SubElement(root, "serviceRequestAssignmentEdit")
        ET.SubElement(sr_edit, "assignmentId").text = str(assignment_id)
        if "startDate" in fields:
            ET.SubElement(sr_edit, "startDate").text = fields["startDate"]
        if "endDate" in fields:
            ET.SubElement(sr_edit, "endDate").text = fields["endDate"]
        if "allDayEvent" in fields:
            ET.SubElement(sr_edit, "allDayEvent").text = str(
                fields["allDayEvent"]
            ).lower()
        if "assignmentComment" in fields:
            ET.SubElement(sr_edit, "assignmentComment").text = fields[
                "assignmentComment"
            ]
        if "assigneeUserIds" in fields:
            assignees = ET.SubElement(sr_edit, "assignedTo")
            for uid in fields["assigneeUserIds"]:
                ET.SubElement(assignees, "userId").text = str(self._validate_positive_id(uid, "assignee_user_id"))
        xml_data = ET.tostring(root, encoding="utf-8", method="xml")
        return self._post("editAssignment", xml_data=xml_data)

    def delete_assignment(self, assignment_id: int):
        """Delete an assignment from a Service Request."""
        assignment_id = self._validate_positive_id(assignment_id, "assignment_id")
        root = ET.Element("request")
        sr_del = ET.SubElement(root, "serviceRequestDeleteAssignment")
        ET.SubElement(sr_del, "assignmentId").text = str(assignment_id)
        xml_data = ET.tostring(root, encoding="utf-8", method="xml")
        return self._post("deleteAssignment", xml_data=xml_data)

    def complete_assignment(self, assignment_id: int, comment: str | None = None):
        """Mark an assignment complete."""
        assignment_id = self._validate_positive_id(assignment_id, "assignment_id")
        root = ET.Element("request")
        sr_comp = ET.SubElement(root, "serviceRequestAssignmentComplete")
        ET.SubElement(sr_comp, "assignmentId").text = str(assignment_id)
        if comment:
            ET.SubElement(sr_comp, "completionComment").text = comment
        xml_data = ET.tostring(root, encoding="utf-8", method="xml")
        return self._post("completeAssignment", xml_data=xml_data)

    # -------------------------------------------------------------------------
    # COMMENTS / LABOR / MATERIALS SHORTCUTS
    # -------------------------------------------------------------------------
    def add_comment(
        self,
        service_request_id: int,
        text: str,
        comment_is_public: bool | None = None,
        user_id: int | None = None,
    ):
        """Add a comment to a Service Request."""
        service_request_id = self._validate_positive_id(service_request_id, "service_request_id")
        if not str(text or "").strip():
            raise ValueError("comment text is required")
        root = ET.Element("request")
        sr_comment = ET.SubElement(root, "serviceRequestAddComment")
        ET.SubElement(sr_comment, "serviceRequestId").text = str(service_request_id)
        ET.SubElement(sr_comment, "comment").text = text
        if user_id is not None:
            ET.SubElement(sr_comment, "userId").text = str(user_id)
        if comment_is_public is not None:
            ET.SubElement(sr_comment, "commentIsPublic").text = str(
                comment_is_public
            ).lower()
        xml_data = ET.tostring(root, encoding="utf-8", method="xml")
        return self._post("addComment", xml_data=xml_data)

    def add_labor(self, service_request_id: int, user_id: int, duration: str, **fields):
        """
        Add a labor entry to a Service Request.

        Required: service_request_id, user_id, duration.
        Optional fields: dateWorked, startTime, comment, itemId, itemDescription,
        billable, commentIsPublic, etc.
        """
        service_request_id = self._validate_positive_id(service_request_id, "service_request_id")
        user_id = self._validate_positive_id(user_id, "user_id")
        root = ET.Element("request")
        sr_labor = ET.SubElement(root, "serviceRequestAddLabor")
        ET.SubElement(sr_labor, "serviceRequestId").text = str(service_request_id)
        ET.SubElement(sr_labor, "userId").text = str(user_id)
        ET.SubElement(sr_labor, "duration").text = duration
        for key, val in fields.items():
            ET.SubElement(sr_labor, key).text = str(val)
        xml_data = ET.tostring(root, encoding="utf-8", method="xml")
        return self._post("addLabor", xml_data=xml_data)

    def edit_labor(self, labor_id: int, **fields):
        """Edit an existing labor item on a Service Request."""
        labor_id = self._validate_positive_id(labor_id, "labor_id")
        root = ET.Element("request")
        sr_labor = ET.SubElement(root, "serviceRequestEditLabor")
        ET.SubElement(sr_labor, "laborId").text = str(labor_id)
        for key, val in fields.items():
            ET.SubElement(sr_labor, key).text = str(val)
        xml_data = ET.tostring(root, encoding="utf-8", method="xml")
        return self._post("editLabor", xml_data=xml_data)

    def add_material(
        self, service_request_id: int, item_id: int, item_quantity: int, **fields
    ):
        """Add a materials line to a Service Request."""
        service_request_id = self._validate_positive_id(service_request_id, "service_request_id")
        item_id = self._validate_positive_id(item_id, "item_id")
        root = ET.Element("request")
        sr_mat = ET.SubElement(root, "serviceRequestAddMaterial")
        ET.SubElement(sr_mat, "serviceRequestId").text = str(service_request_id)
        ET.SubElement(sr_mat, "itemId").text = str(item_id)
        ET.SubElement(sr_mat, "itemQuantity").text = str(item_quantity)
        for key, val in fields.items():
            ET.SubElement(sr_mat, key).text = str(val)
        xml_data = ET.tostring(root, encoding="utf-8", method="xml")
        return self._post("addMaterial", xml_data=xml_data)

    def edit_material(self, material_id: int, **fields):
        """Edit a materials line on a Service Request."""
        material_id = self._validate_positive_id(material_id, "material_id")
        root = ET.Element("request")
        sr_mat = ET.SubElement(root, "serviceRequestEditMaterial")
        ET.SubElement(sr_mat, "materialId").text = str(material_id)
        for key, val in fields.items():
            ET.SubElement(sr_mat, key).text = str(val)
        xml_data = ET.tostring(root, encoding="utf-8", method="xml")
        return self._post("editMaterial", xml_data=xml_data)

    # -------------------------------------------------------------------------
    # INTERNAL HELPERS
    # -------------------------------------------------------------------------
    def _populate_common_fields(self, node: ET.Element, fields: dict):
        """Attach common service request fields (description, priority, etc.)."""
        # Custom fields
        custom_fields = fields.pop("customFields", None) or fields.pop(
            "custom_fields", None
        )
        if custom_fields:
            cf_parent = ET.SubElement(node, "customFields")
            for name, val in custom_fields.items():
                ET.SubElement(cf_parent, "customField", {"name": str(name)}).text = str(
                    val
                )

        # Equipment list
        equipment_list = fields.pop("equipmentToService", None) or fields.pop(
            "equipment_to_service", None
        )
        if equipment_list:
            equipment_parent = ET.SubElement(node, "equipmentToService")
            for eq_id in equipment_list:
                ET.SubElement(equipment_parent, "equipmentId").text = str(eq_id)

        for key, val in fields.items():
            if val is None:
                continue
            ET.SubElement(node, key).text = str(val)

    @staticmethod
    def _validate_positive_id(value: int, field_name: str) -> int:
        if isinstance(value, bool):
            raise ValueError(f"{field_name} must be a positive integer")
        try:
            normalized = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{field_name} must be a positive integer") from exc
        if normalized <= 0:
            raise ValueError(f"{field_name} must be a positive integer")
        return normalized

    @staticmethod
    def _validate_required_text(value: str, field_name: str) -> str:
        normalized = str(value or "").strip()
        if not normalized:
            raise ValueError(f"{field_name} is required")
        return normalized

    @staticmethod
    def _validate_optional_text(value: str | None, field_name: str) -> str | None:
        if value is None:
            return None
        normalized = str(value).strip()
        if not normalized:
            raise ValueError(f"{field_name} cannot be blank")
        return normalized

    @classmethod
    def _validate_date_field(cls, value: str, field_name: str) -> str:
        normalized = cls._validate_required_text(value, field_name)
        if normalized not in SUPPORTED_DATE_FIELDS:
            supported = ", ".join(sorted(SUPPORTED_DATE_FIELDS))
            raise ValueError(f"{field_name} must be one of: {supported}")
        return normalized

    @staticmethod
    def _extract_complaint(detailed_description: str | None) -> str | None:
        """Return the technician-facing complaint from BlueFolder detail text."""
        if not detailed_description or not detailed_description.strip():
            return None

        text = detailed_description.replace("\r\n", "\n").replace("\r", "\n").strip()
        paragraphs = [part.strip() for part in text.split("\n\n") if part.strip()]
        if not paragraphs:
            return None

        lines = [line.strip() for line in text.split("\n") if line.strip()]
        if not lines:
            return None

        first_paragraph = paragraphs[0]
        first_paragraph_lower = first_paragraph.lower()

        # Samsung notes can put the useful symptom after a generated summary in
        # the same paragraph, e.g. "... | GenAI Symptoms: No water and no ice".
        symptoms_marker = "genai symptoms:"
        marker_index = first_paragraph_lower.find(symptoms_marker)
        if marker_index != -1:
            value = first_paragraph[marker_index + len(symptoms_marker):].strip()
            return value or None

        # Some sources put an unpunctuated heading on its own line.
        # Strip only an exact heading, not complaint text beginning with it.
        symptoms_heading = "genai symptoms"
        first_line, _, remaining = first_paragraph.partition("\n")
        if first_line.strip().lower() == symptoms_heading:
            return remaining.strip() or None

        problem_heading = "problem description"
        if first_paragraph_lower == problem_heading:
            return None
        if first_paragraph_lower.startswith(problem_heading):
            value = first_paragraph[len(problem_heading):].lstrip(":").strip()
            return value or None

        return first_paragraph

    @classmethod
    def _parse_service_request(cls, sr: ET.Element) -> dict:
        address = sr.findtext("customerLocationStreetAddress") or sr.findtext("locationAddress")
        city = sr.findtext("customerLocationCity") or sr.findtext("locationCity")
        state = sr.findtext("customerLocationState") or sr.findtext("locationState")
        zip_code = sr.findtext("customerLocationPostalCode") or sr.findtext("locationZip")
        equipment = [cls._parse_equipment_item(item) for item in sr.findall("./equipmentToService/equipmentItem")]
        if not equipment:
            equipment = [cls._parse_equipment_item(item) for item in sr.findall(".//equipmentToService/equipment")]
        locality = " ".join(part for part in [city, state, zip_code] if part).strip()
        detailed_description = sr.findtext("detailedDescription")
        return {
            "id": sr.findtext("serviceRequestId") or sr.findtext("id"),
            "linkedToServiceRequestId": sr.findtext("linkedToServiceRequestId"),
            "description": sr.findtext("description") or sr.findtext("subject"),
            "detailedDescription": detailed_description,
            "complaint": cls._extract_complaint(detailed_description),
            "status": sr.findtext("status") or sr.findtext("serviceRequestStatus"),
            "statusName": sr.findtext("status") or sr.findtext("serviceRequestStatusName"),
            "statusLastUpdated": sr.findtext("statusLastUpdated"),
            "statusAgeHours": sr.findtext("statusAge_hours"),
            "customerId": sr.findtext("customerId"),
            "customerName": sr.findtext("customerName"),
            "customerLocationId": sr.findtext("customerLocationId"),
            "externalId": sr.findtext("externalId"),
            "address": address,
            "city": city,
            "state": state,
            "zip": zip_code,
            "formattedAddress": ", ".join(part for part in [address, locality] if part),
            "start": sr.findtext("dateTimeStart"),
            "end": sr.findtext("dateTimeEnd"),
            "userIds": [u.text for u in sr.findall(".//assignedTo/userId") if u.text],
            "equipment": equipment,
            "modelNumber": cls._first_equipment_value(equipment, "modelNumber", "model"),
            "serialNumber": cls._first_equipment_value(equipment, "serialNumber"),
            "brand": cls._first_equipment_value(equipment, "brand", "manufacturer"),
            "applianceType": cls._first_equipment_value(equipment, "applianceType", "type", "category", "name"),
        }

    @staticmethod
    def _parse_equipment_item(item: ET.Element) -> dict:
        return {
            "id": item.findtext("equipmentId") or item.findtext("id"),
            "name": item.findtext("equipName") or item.findtext("name"),
            "type": item.findtext("equipType") or item.findtext("type"),
            "category": item.findtext("category"),
            "manufacturer": item.findtext("mfrName") or item.findtext("manufacturer"),
            "brand": item.findtext("mfrName") or item.findtext("brand"),
            "model": item.findtext("modelNo") or item.findtext("model"),
            "modelNumber": item.findtext("modelNo") or item.findtext("modelNumber"),
            "serialNumber": item.findtext("serialNo") or item.findtext("serialNumber"),
        }

    @staticmethod
    def _first_equipment_value(equipment: list[dict], *keys: str) -> str | None:
        for item in equipment:
            for key in keys:
                value = item.get(key)
                if value:
                    return str(value)
        return None

