import os
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET
from bluefolder_api.service_request_evidence import EvidenceError, summarize_service_request

def fixture(contact='<customerContactId>7</customerContactId><customerId>8</customerId><customerContactPhone>207-555-0100</customerContactPhone>',
    assignments='<assignments><assignment><assignmentId>22</assignmentId><isComplete>true</isComplete><dateTimeCompleted>2025-01-02T10:00:00Z</dateTimeCompleted></assignment><assignment><assignmentId>23</assignmentId><isComplete>false</isComplete></assignment></assignments>', req_id='123'):
    return ET.fromstring(f'<response status="ok"><serviceRequest><serviceRequestId>{req_id}</serviceRequestId>{contact}{assignments}</serviceRequest></response>')

class TestEvidence(unittest.TestCase):
    def test_known_contact_and_history(self):
        row = summarize_service_request(fixture(), '123')
        self.assertEqual(row['contactStatus'], 'SingleCandidate')
        self.assertEqual(row['completedAssignmentCount'], 1)
        self.assertFalse(row['firstTripVerified'])
        self.assertNotIn('phoneCandidate', row)
        self.assertNotIn('207', str(row))
        self.assertEqual(row['assignmentCount'], 2)
    def test_internal_candidate(self):
        self.assertEqual(summarize_service_request(fixture(),'123',include_candidate=True)['phoneCandidate'], '207-555-0100')
    def test_two_distinct_numbers(self):
        root=fixture(); ET.SubElement(root.find('serviceRequest'),'customerContactPhoneMobile').text='207-555-0101'
        result=summarize_service_request(root,'123',include_candidate=True)
        self.assertEqual(result['contactStatus'],'MultipleDistinctNeedsReview')
        self.assertNotIn('phoneCandidate',result)
    def test_same_phone(self):
        root=fixture(); ET.SubElement(root.find('serviceRequest'),'customerContactPhoneMobile').text='(207) 555 0100'
        self.assertEqual(summarize_service_request(root,'123')['validDistinctPhoneCount'],1)
    def test_unverified_contact(self):
        result=summarize_service_request(fixture(contact='<customerContactPhone>207-555-0100</customerContactPhone>'),'123',include_candidate=True)
        self.assertEqual(result['contactStatus'],'UnverifiedContact'); self.assertNotIn('phoneCandidate',result)
    def test_invalid_phone(self):
        result=summarize_service_request(fixture(contact='<customerContactId>7</customerContactId><customerId>8</customerId><customerContactPhone>not-phone</customerContactPhone>'),'123')
        self.assertEqual(result['contactStatus'],'InvalidPhoneNeedsReview')
    def test_empty_assignments(self):
        result=summarize_service_request(fixture(assignments='<assignments/>'),'123')
        self.assertEqual(result['assignmentCount'],0)
    def test_missing_assignments(self):
        self.assertIsNone(summarize_service_request(fixture(assignments=''),'123')['assignmentCount'])
    def test_duplicate_assignment(self):
        root=fixture(); root.find('serviceRequest/assignments/assignment/assignmentId').text='23'
        result=summarize_service_request(root,'123')
        self.assertEqual(result['assignmentStatus'],'AssignmentIdentityNeedsReview')
        self.assertIsNone(result['assignmentCount'])
    def test_completed_without_timestamp(self):
        root=fixture(); root.find('serviceRequest/assignments/assignment/dateTimeCompleted').text=None
        self.assertIsNone(summarize_service_request(root,'123')['completedAssignmentCount'])
    def test_identity_fail(self):
        with self.assertRaises(EvidenceError): summarize_service_request(fixture(req_id='124'),'123')
    def test_status_fail(self):
        root=fixture(); root.set('status','fail')
        with self.assertRaises(EvidenceError): summarize_service_request(root,'123')
    def test_stream_incomplete(self):
        root=fixture(); root.set('streamed','true')
        with self.assertRaises(EvidenceError): summarize_service_request(root,'123')

class TestFacade(unittest.TestCase):
    def setUp(self):
        from bluefolder_api.web_api import create_app
        class S:
            def get_by_id(self, id): return fixture(req_id=str(id))
        class C:
            service_requests=S()
        self.client=create_app(C).test_client()
    def test_no_key_disabled(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(self.client.get('/service-requests/123/contact-assignment-evidence').status_code,503)
    def test_wrong_key_denied(self):
        with patch.dict(os.environ, {'ARCOM_WRAPPER_API_KEY':'synthetic'}):
            self.assertEqual(self.client.get('/service-requests/123/contact-assignment-evidence').status_code,401)
    def test_route_is_aggregate_only(self):
        with patch.dict(os.environ, {'ARCOM_WRAPPER_API_KEY':'synthetic'}):
            url='/service-requests/123/contact-assignment-evidence'
            headers={'X-ARCOM-API-Key':'synthetic'}
            res=self.client.get(url,headers=headers)
            self.assertEqual(res.status_code,200);self.assertEqual(res.headers['Cache-Control'],'no-store')
            self.assertNotIn('207',res.get_data(as_text=True))
            self.assertEqual(res.json['completedAssignmentCount'],1)
            self.assertEqual(self.client.get(url+'?includePhone=true',headers=headers).status_code,400)

if __name__=='__main__': unittest.main()

class TestVerifiedContactRoute(unittest.TestCase):
    def setUp(self):
        from bluefolder_api.web_api import create_app
        self.calls=[]
        outer=self
        class S:
            def get_by_id(self,id):
                outer.calls.append(id)
                return outer.raw
        class C: service_requests=S()
        self.raw=fixture()
        self.client=create_app(C).test_client()
        self.url='/service-requests/123/verified-contact'
        self.shared="synthetic-wrapper-fixture-key-only-123456789"
        self.key={'X-ARCOM-API-Key':self.shared}
        self.enabled={'ARCOM_WRAPPER_API_KEY':self.shared,'ARCOM_ENABLE_VERIFIED_CONTACT':'true','ARCOM_ENABLE_SHARED_KEY_VERIFIED_CONTACT':'true'}
    def test_feature_off_and_no_key(self):
        with patch.dict(os.environ,{'ARCOM_ENABLE_VERIFIED_CONTACT':'true'},clear=True):
            self.assertEqual(self.client.get(self.url).status_code,503)
        with patch.dict(os.environ,{'ARCOM_WRAPPER_API_KEY':self.shared},clear=True):
            self.assertEqual(self.client.get(self.url,headers=self.key).status_code,403)
        with patch.dict(os.environ,{**self.enabled,'ARCOM_ENABLE_VERIFIED_CONTACT':'false'},clear=True):
            self.assertEqual(self.client.get(self.url,headers=self.key).status_code,403)
        self.assertEqual(self.calls,[])
    def test_shared_key_requires_separate_opt_in(self):
        with patch.dict(os.environ,{'ARCOM_WRAPPER_API_KEY':self.shared,'ARCOM_ENABLE_VERIFIED_CONTACT':'true'},clear=True):
            self.assertEqual(self.client.get(self.url,headers=self.key).status_code,403)
        self.assertEqual(self.calls,[])
    def test_wrong_key(self):
        with patch.dict(os.environ,self.enabled,clear=True):
            self.assertEqual(self.client.get(self.url).status_code,401)
            self.assertEqual(self.client.get(self.url,headers={'X-ARCOM-API-Key':'wrong'}).status_code,401)
        self.assertEqual(self.calls,[])
    def test_shared_key_requires_strong_configuration(self):
        for key in ('', 'short', 'non-ascii-ü' * 5):
            with patch.dict(os.environ,{**self.enabled,'ARCOM_WRAPPER_API_KEY':key},clear=True):
                self.assertEqual(self.client.get(self.url,headers={'X-ARCOM-API-Key':key}).status_code,503)
        self.assertEqual(self.calls,[])
    def test_shared_key_still_respects_legacy_authentication(self):
        with patch.dict(os.environ,self.enabled,clear=True):
            self.assertEqual(self.client.get('/service-requests/123/contact-assignment-evidence').status_code,401)
            res=self.client.get('/service-requests/123/contact-assignment-evidence',headers=self.key)
            self.assertEqual(res.status_code,200)
        self.assertEqual(self.calls,[123])
    def test_minimal_candidate(self):
        with patch.dict(os.environ,self.enabled,clear=True):
            res=self.client.get(self.url,headers=self.key)
            self.assertEqual(res.status_code,200); self.assertEqual(res.headers['Cache-Control'],'no-store')
            self.assertEqual(res.json,{'serviceRequestId':'123','sourceStatus':'Verified','contactStatus':'SingleCandidate','phoneCandidate':'207-555-0100','phoneSource':'serviceRequestContactPhone'})
        self.assertEqual(self.calls,[123])
    def test_mobile_only(self):
        self.raw=fixture(contact='<customerContactId>7</customerContactId><customerId>8</customerId><customerContactPhoneMobile>207-555-0101</customerContactPhoneMobile>')
        with patch.dict(os.environ,self.enabled,clear=True):
            self.assertEqual(self.client.get(self.url,headers=self.key).json['phoneSource'],'serviceRequestContactMobile')
    def test_conflict_and_bad_source(self):
        ET.SubElement(self.raw.find('serviceRequest'),'customerContactPhoneMobile').text='207-555-0101'
        with patch.dict(os.environ,self.enabled,clear=True):
            body=self.client.get(self.url,headers=self.key).json
            self.assertEqual(body['contactStatus'],'MultipleDistinctNeedsReview')
            self.assertIsNone(body['phoneCandidate'])
            self.raw=fixture(req_id='124')
            res=self.client.get(self.url,headers=self.key)
            self.assertEqual(res.status_code,502)
            self.assertNotIn('207',res.get_data(as_text=True))
    def test_parameters_rejected(self):
        with patch.dict(os.environ,self.enabled,clear=True):
            self.assertEqual(self.client.get(self.url+'?contactId=99',headers=self.key).status_code,400)
        self.assertEqual(self.calls,[])


def test_health_revision_preserves_existing_json_contract(monkeypatch):
    from bluefolder_api.web_api import create_app
    monkeypatch.setenv("ARCOM_WRAPPER_API_KEY", "synthetic")
    app = create_app(client_factory=lambda: (_ for _ in ()).throw(AssertionError("no source call")))
    result = app.test_client().get("/health")
    assert result.status_code == 200
    assert result.get_json() == {"status": "ok"}
    assert result.headers["X-ARCOM-Connector-Revision"] == "contact-evidence-v3"
    assert result.headers["X-ARCOM-Contact-Auth-Mode"] == "shared-wrapper-opt-in-v1"
