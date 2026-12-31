"""Mutation helpers for service requests: add/edit, assignment, comments, labor, materials."""

import xml.etree.ElementTree as ET
import pytest

from bluefolder_api.service_requests import BlueFolderServiceRequests


class DummySession:
    def __init__(self):
        self.calls = []

    def post(self, url, data=None, headers=None, timeout=None, **kwargs):
        self.calls.append({"url": url, "data": data})

        class Resp:
            status_code = 200
            content = b"<response status='ok'></response>"
            text = "<response status='ok'></response>"

        return Resp()


class DummyClient:
    def __init__(self):
        self.base_url = "https://example.bluefolder.com/api/2.0"
        self.session = DummySession()
        self.api_key = "key"
        self.account = "example"


@pytest.fixture
def sr():
    return BlueFolderServiceRequests(client=DummyClient())


def test_add_builds_xml(sr):
    sr.add(description="Test", customerId=1, customFields={"foo": "bar"})
    data = sr.session.calls[-1]["data"]
    xml = ET.fromstring(data)
    assert xml.find(".//description").text == "Test"
    assert xml.find(".//customerId").text == "1"
    assert xml.find(".//customField[@name='foo']").text == "bar"


def test_add_assignment(sr):
    sr.add_assignment(123, [1, 2], start_date="2025.01.01 12:00 AM")
    data = sr.session.calls[-1]["data"]
    xml = ET.fromstring(data)
    assert xml.find(".//serviceRequestId").text == "123"
    assert xml.find(".//serviceRequestAssignmentAdd") is not None
    assignees = [u.text for u in xml.findall(".//assignedTo/userId")]
    assert assignees == ["1", "2"]


def test_edit_assignment(sr):
    sr.edit_assignment(
        456,
        assignmentComment="ETA update",
        assigneeUserIds=[7],
    )
    data = sr.session.calls[-1]["data"]
    xml = ET.fromstring(data)
    assert xml.find(".//serviceRequestAssignmentEdit") is not None
    assert xml.find(".//assignmentId").text == "456"
    assert xml.find(".//assignmentComment").text == "ETA update"
    assignees = [u.text for u in xml.findall(".//assignedTo/userId")]
    assert assignees == ["7"]


def test_complete_assignment(sr):
    sr.complete_assignment(789, comment="done")
    data = sr.session.calls[-1]["data"]
    xml = ET.fromstring(data)
    assert xml.find(".//serviceRequestAssignmentComplete") is not None
    assert xml.find(".//assignmentId").text == "789"
    assert xml.find(".//completionComment").text == "done"


def test_add_comment(sr):
    sr.add_comment(10, "hello", comment_is_public=True, user_id=42)
    data = sr.session.calls[-1]["data"]
    xml = ET.fromstring(data)
    assert xml.find(".//serviceRequestId").text == "10"
    assert xml.find(".//comment").text == "hello"
    assert xml.find(".//userId").text == "42"
    assert xml.find(".//commentIsPublic").text == "true"


def test_list_for_range_includes_status_fields(sr, monkeypatch):
    response = ET.fromstring(
        """
        <response status="ok">
          <serviceRequestList>
            <serviceRequest>
              <id>123</id>
              <subject>Test SR</subject>
              <serviceRequestStatus>Need Parts/Schedule</serviceRequestStatus>
              <serviceRequestStatusName>Need Parts/Schedule</serviceRequestStatusName>
              <statusLastUpdated>2026.04.01 08:00 AM</statusLastUpdated>
              <statusAge_hours>12</statusAge_hours>
              <customerId>456</customerId>
              <locationAddress>180 E Hebron Rd</locationAddress>
              <locationCity>Hebron</locationCity>
              <locationState>ME</locationState>
              <locationZip>04238</locationZip>
              <equipmentToService>
                <equipment>
                  <equipmentId>eq-1</equipmentId>
                  <brand>Whirlpool</brand>
                  <modelNumber>WRS325SDHZ</modelNumber>
                  <type>Refrigerator</type>
                </equipment>
              </equipmentToService>
              <assignedTo>
                <userId>9001</userId>
                <userId />
                <userId>9002</userId>
              </assignedTo>
            </serviceRequest>
          </serviceRequestList>
        </response>
        """
    )
    monkeypatch.setattr(sr, "_post", lambda action, xml_data=None: response)

    rows = sr.list_for_range("2026.04.01 12:00 AM", "2026.04.08 11:59 PM")

    assert rows == [
        {
            "id": "123",
            "linkedToServiceRequestId": None,
            "description": "Test SR",
            "detailedDescription": None,
            "complaint": None,
            "status": "Need Parts/Schedule",
            "statusName": "Need Parts/Schedule",
            "statusLastUpdated": "2026.04.01 08:00 AM",
            "statusAgeHours": "12",
            "customerId": "456",
            "customerName": None,
            "customerLocationId": None,
            "externalId": None,
            "address": "180 E Hebron Rd",
            "city": "Hebron",
            "state": "ME",
            "zip": "04238",
            "formattedAddress": "180 E Hebron Rd, Hebron ME 04238",
            "start": None,
            "end": None,
            "userIds": ["9001", "9002"],
            "equipment": [
                {
                    "id": "eq-1",
                    "name": None,
                    "type": "Refrigerator",
                    "category": None,
                    "manufacturer": None,
                    "brand": "Whirlpool",
                    "model": None,
                    "modelNumber": "WRS325SDHZ",
                    "serialNumber": None,
                }
            ],
            "modelNumber": "WRS325SDHZ",
            "serialNumber": None,
            "brand": "Whirlpool",
            "applianceType": "Refrigerator",
        }
    ]


def test_list_for_status_range_builds_bounded_status_filter(sr, monkeypatch):
    response = ET.fromstring("<response status='ok'><serviceRequestList /></response>")
    calls = []

    def fake_post(action, xml_data=None):
        calls.append(xml_data)
        return response

    monkeypatch.setattr(sr, "_post", fake_post)

    sr.list_for_status_range(
        status="Need Parts/Schedule",
        start_date="2026.04.01 12:00 AM",
        end_date="2026.04.01 11:59 PM",
        date_field="dateTimeClosed",
    )

    xml = ET.fromstring(calls[-1])
    assert xml.find(".//serviceRequestList/status").text == "Need Parts/Schedule"
    date_range = xml.find(".//serviceRequestList/dateRange")
    assert date_range.attrib["dateField"] == "dateTimeClosed"


def test_list_for_range_rejects_unknown_date_field(sr):
    with pytest.raises(ValueError, match="date_field must be one of"):
        sr.list_for_range("2026.04.01 12:00 AM", "2026.04.01 11:59 PM", date_field="allTime")


def test_service_request_helpers_validate_required_ids(sr):
    invalid_calls = (
        lambda: sr.get_by_id(0),
        lambda: sr.get_by_id(True),
        lambda: sr.get_history(""),
        lambda: sr.add_assignment(100, []),
        lambda: sr.add_assignment(0, [1]),
        lambda: sr.edit_assignment(0),
        lambda: sr.delete_assignment(None),
        lambda: sr.complete_assignment(-1),
        lambda: sr.add_comment(10, " "),
        lambda: sr.add_labor(10, 0, "1.0"),
        lambda: sr.edit_labor(""),
        lambda: sr.add_material(10, 0, 1),
        lambda: sr.edit_material(0),
    )

    for call in invalid_calls:
        with pytest.raises(ValueError):
            call()


@pytest.mark.parametrize(
    ("detail", "expected"),
    [
        ("No power to unit\n\nCustomer reset breaker.", "No power to unit"),
        ("Problem Description\r\nNO POWER\r\n\r\nWarranty boilerplate", "NO POWER"),
        ("GenAI Symptoms\nIce maker not producing ice\n\nGenerated notes", "Ice maker not producing ice"),
        ("GenAI Symptoms: Washer will not drain\n\nGenerated notes", "Washer will not drain"),
        ("GENAI SYMPTOMS\r\nDryer runs cold", "Dryer runs cold"),
        ("GenAI Symptoms\n", None),
        ("GenAI Symptoms appear in the device log", "GenAI Symptoms appear in the device log"),
        ("GenAI Symptoms\nFirst symptom\nSecond symptom\n\nMore notes", "First symptom\nSecond symptom"),
        (
            " GenAI Summary: The customer called about their refrigerator not producing water and ice. "
            "They had previously spoken to a technician who provided troubleshooting steps, but the issue persisted. "
            "| GenAI Symptoms: No water and no ice coming out of the refrigerator\n\nService Fee: 129.00",
            "No water and no ice coming out of the refrigerator",
        ),
        (
            "Problem Description\nFirst complaint line\nSecond complaint line\n\nWarranty boilerplate",
            "First complaint line\nSecond complaint line",
        ),
        ("", None),
        (None, None),
    ],
)
def test_extract_complaint(detail, expected):
    assert BlueFolderServiceRequests._extract_complaint(detail) == expected


def test_parse_service_request_exposes_fielddesk_equipment_projection():
    xml = ET.fromstring("""
    <serviceRequest>
      <serviceRequestId>102052</serviceRequestId>
      <detailedDescription>Problem Description\nNO POWER\n\nBoilerplate</detailedDescription>
      <equipmentToService><equipmentItem>
        <equipmentId>eq-1</equipmentId>
        <equipName>Dryer</equipName>
        <mfrName>GE</mfrName>
        <modelNo>GTD48EAS0WWB</modelNo>
        <serialNo>RA874021C</serialNo>
      </equipmentItem></equipmentToService>
    </serviceRequest>
    """)
    row = BlueFolderServiceRequests._parse_service_request(xml)
    assert row["brand"] == "GE"
    assert row["applianceType"] == "Dryer"
    assert row["modelNumber"] == "GTD48EAS0WWB"
    assert row["serialNumber"] == "RA874021C"
    assert row["complaint"] == "NO POWER"


def test_global_list_matches_documented_bluefolder_xml(sr, monkeypatch):
    calls = []

    def fake_post(action, xml_data=None):
        calls.append((action, ET.fromstring(xml_data)))
        return ET.fromstring("""
          <response status="ok">
            <serviceRequestList>
              <serviceRequest>
                <serviceRequestId>103476</serviceRequestId>
                <description>Refrigerator not cooling</description>
                <status>Open</status>
                <customerName>Example Customer</customerName>
              </serviceRequest>
            </serviceRequestList>
            <filtersApplied>
              <dateRange dateField="dateTimeCreated" wasDefaulted="false">
                <startDate>11-01-2026 12:00 AM</startDate>
                <endDate>11-05-2026 11:59 PM</endDate>
              </dateRange>
            </filtersApplied>
          </response>
        """)

    monkeypatch.setattr(sr, "_post", fake_post)
    rows, filters = sr.list_for_range_with_filters(
        "11-01-2026 12:00 AM", "11-05-2026 11:59 PM", status="open"
    )
    assert len(rows) == 1
    assert rows[0]["id"] == "103476"
    assert filters == {
        "dateField": "dateTimeCreated",
        "wasDefaulted": False,
        "startDate": "11-01-2026 12:00 AM",
        "endDate": "11-05-2026 11:59 PM",
    }
    action, xml = calls[0]
    assert action == "list"
    node = xml.find("./serviceRequestList")
    assert node.findtext("listType") == "basic"
    assert node.findtext("status") == "open"
    dr = node.find("dateRange")
    assert dr.attrib["dateField"] == "dateTimeCreated"
    assert dr.findtext("startDate") == "11-01-2026 12:00 AM"
    assert dr.findtext("endDate") == "11-05-2026 11:59 PM"
    assert dr.find("dateRangeStart") is None
    assert dr.find("dateRangeEnd") is None


def test_global_list_rejects_undocumented_date_fields(sr):
    with pytest.raises(ValueError, match="supports dateTimeCreated or dateTimeClosed"):
        sr.list_for_range("11-01-2026 12:00 AM", "11-05-2026 11:59 PM", date_field="dateTimeScheduled")


def test_global_list_rejects_failed_bluefolder_result(sr, monkeypatch):
    monkeypatch.setattr(sr, "_post", lambda action, xml_data=None: ET.fromstring(
        '<response status="ok" streamed="true"><serviceRequestList />'
        '<result status="fail"><message>Incomplete response</message></result></response>'
    ))
    with pytest.raises(ValueError, match="stream failed"):
        sr.list_for_range("11-01-2026 12:00 AM", "11-05-2026 11:59 PM")



@pytest.mark.parametrize("statuses,should_succeed", [
    (["Closed", "Closed"], True),
    ([], True),
    (["Scheduled"], False),
    ([""], False),
])
def test_open_404_requires_verified_empty_nonclosed_window(sr, monkeypatch, statuses, should_succeed):
    from bluefolder_api.exceptions import BlueFolderQueryError
    error = ET.fromstring('<response status="fail"><error><code>404</code><message>Unknown upstream message</message></error></response>')
    success = ET.Element("response", status="ok")
    listing = ET.SubElement(success, "serviceRequestList")
    for status in statuses:
        row = ET.SubElement(listing, "serviceRequest")
        ET.SubElement(row, "status").text = status
    calls = []
    def post(action, xml_data):
        calls.append(ET.fromstring(xml_data))
        return error if len(calls) == 1 else success
    monkeypatch.setattr(sr, "_post", post)
    if should_succeed:
        assert sr.list_for_range("05-18-2026 12:00 AM", "06-16-2026 11:59 PM", status="open") == []
    else:
        with pytest.raises(BlueFolderQueryError):
            sr.list_for_range("05-18-2026 12:00 AM", "06-16-2026 11:59 PM", status="open")
    assert len(calls) == 2
    assert calls[0].findtext("./serviceRequestList/status") == "open"
    assert calls[1].find("./serviceRequestList/status") is None


def test_unfiltered_404_is_not_hidden(sr, monkeypatch):
    from bluefolder_api.exceptions import BlueFolderQueryError
    monkeypatch.setattr(sr, "_post", lambda *a, **kw: ET.fromstring(
        '<response status="fail"><error><code>404</code></error></response>'))
    with pytest.raises(BlueFolderQueryError):
        sr.list_for_range("05-18-2026 12:00 AM", "06-16-2026 11:59 PM")
