from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from sqlalchemy import select
from sqlalchemy.orm import Session
from fastapi.testclient import TestClient
from app.main import app
from app.models import User, RepairEvent, EventMembership, RepairTicket, PartInventory
from app.security import hash_password, hash_secret


def register(client, email="owner@example.com", name="Event Owner"):
    r = client.post("/api/auth/register", json={"email": email, "name": name, "password": "StrongPassword!2026"})
    assert r.status_code == 201, r.text
    return r.json()


def create_open_event(client, capacity=10):
    r = client.post("/api/events", json={"name":"Community Repair Day", "venue":"Town Hall Workshop", "description":"Bring it in.", "capacity":capacity})
    assert r.status_code == 201, r.text
    event = r.json()
    assert client.post(f"/api/events/{event['id']}/open").status_code == 200
    return event


def invite_technician(client, email, name):
    invite = client.post(f"/api/events/{client.event_id}/invites", json={"email":email})
    assert invite.status_code == 201, invite.text
    token = invite.json()["invite_token"]
    tech = TestClient(app)
    accepted = tech.post("/api/auth/accept-invite", json={"token":token,"name":name,"password":"TechnicianStrong!2026"})
    assert accepted.status_code == 201, accepted.text
    return tech


def new_ticket(client, join_code, item="Desk lamp"):
    r=client.post(f"/api/public/events/{join_code}/tickets",json={"visitor_name":"Maya Chen","item_name":item,"category":"Small appliances","issue":"The lamp flickers when the cable moves.","priority":"normal"})
    assert r.status_code==201,r.text
    return r.json()


def queue_ticket(client,event_id,ticket_id):
    tickets=client.get(f"/api/events/{event_id}/tickets").json()
    item=next(t for t in tickets if t["id"]==ticket_id)
    one=client.post(f"/api/tickets/{ticket_id}/transition",json={"status":"triaged","expected_version":item["version"],"note":"Checked at intake"})
    assert one.status_code==200,one.text
    item=one.json()
    two=client.post(f"/api/tickets/{ticket_id}/transition",json={"status":"queued","expected_version":item["version"],"note":"Ready for a technician"})
    assert two.status_code==200,two.text
    return two.json()


def test_complete_repair_lifecycle(client):
    owner=register(client)
    event=create_open_event(client)
    ticket=new_ticket(client,event["join_code"])
    assert ticket["ticket_number"]=="BEN-0001"
    public=client.get(f"/api/public/tickets/{ticket['ticket_number']}?token={ticket['tracking_token']}")
    assert public.status_code==200
    assert client.get(f"/api/public/tickets/{ticket['ticket_number']}?token=wrong-token-which-is-long-enough").status_code==404

    client.event_id=event["id"]
    tech=invite_technician(client,"tech@example.com","Sam Rivera")
    queued=queue_ticket(client,event["id"],new_ticket_id:=client.get(f"/api/events/{event['id']}/tickets").json()[0]["id"])
    claim=tech.post(f"/api/tickets/{new_ticket_id}/claim")
    assert claim.status_code==200,claim.text
    assert claim.json()["status"]=="claimed"
    current=claim.json()
    for status in ["diagnosing","repairing","ready_for_pickup"]:
        current=tech.post(f"/api/tickets/{new_ticket_id}/transition",json={"status":status,"expected_version":current["version"],"note":"Work update", "visitor_message":True}).json()
    collected=client.post(f"/api/public/tickets/{ticket['ticket_number']}/collect?token={ticket['tracking_token']}")
    assert collected.status_code==200,collected.text
    assert collected.json()["status"]=="collected"


def test_two_technicians_cannot_claim_same_ticket_at_same_time(client):
    register(client)
    event=create_open_event(client)
    client.event_id=event["id"]
    tech_a=invite_technician(client,"a@example.com","Tech A")
    tech_b=invite_technician(client,"b@example.com","Tech B")
    ticket=new_ticket(client,event["join_code"])
    ticket_id=client.get(f"/api/events/{event['id']}/tickets").json()[0]["id"]
    queue_ticket(client,event["id"],ticket_id)

    def claim_with(client_instance):
        return client_instance.post(f"/api/tickets/{ticket_id}/claim")
    a_id=tech_a.get("/api/auth/me").json()["id"]
    b_id=tech_b.get("/api/auth/me").json()["id"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(claim_with,tech_a),pool.submit(claim_with,tech_b)]
        responses=[f.result() for f in futures]
    assert sorted(r.status_code for r in responses)==[200,409]
    fresh=client.get(f"/api/events/{event['id']}/tickets").json()[0]
    assert fresh["assigned_technician_id"] in {a_id,b_id}
    assert fresh["status"]=="claimed"


def test_technician_cannot_claim_a_ticket_outside_their_event(client):
    register(client)
    event_a=create_open_event(client)
    client.event_id=event_a["id"]
    tech=invite_technician(client,"tech-a@example.com","Tech A")
    event_b=create_open_event(client)
    ticket=new_ticket(client,event_b["join_code"])
    ticket_id=client.get(f"/api/events/{event_b['id']}/tickets").json()[0]["id"]
    queue_ticket(client,event_b["id"],ticket_id)
    assert tech.post(f"/api/tickets/{ticket_id}/claim").status_code==403


def test_technician_can_only_hold_one_active_repair(client):
    register(client)
    event=create_open_event(client)
    client.event_id=event["id"]
    tech=invite_technician(client,"one@example.com","One Repair Tech")
    first=new_ticket(client,event["join_code"],"Desk lamp")
    second=new_ticket(client,event["join_code"],"Bluetooth speaker")
    all_tickets=client.get(f"/api/events/{event['id']}/tickets").json()
    for t in all_tickets: queue_ticket(client,event["id"],t["id"])
    all_tickets=client.get(f"/api/events/{event['id']}/tickets").json()
    assert tech.post(f"/api/tickets/{all_tickets[0]['id']}/claim").status_code==200
    assert tech.post(f"/api/tickets/{all_tickets[1]['id']}/claim").status_code==409


def test_stale_ticket_version_is_rejected(client):
    register(client)
    event=create_open_event(client)
    ticket=new_ticket(client,event["join_code"])
    tid=client.get(f"/api/events/{event['id']}/tickets").json()[0]["id"]
    first=client.post(f"/api/tickets/{tid}/transition",json={"status":"triaged","expected_version":1})
    assert first.status_code==200
    stale=client.post(f"/api/tickets/{tid}/transition",json={"status":"cancelled","expected_version":1})
    assert stale.status_code==409


def test_event_capacity_is_enforced_atomically(client):
    register(client)
    event=create_open_event(client,capacity=1)
    first=new_ticket(client,event["join_code"],"First item")
    second=client.post(f"/api/public/events/{event['join_code']}/tickets",json={"visitor_name":"Second Visitor","item_name":"Second item","category":"Other","issue":"This item has a problem."})
    assert second.status_code==409


def test_visitor_cannot_read_internal_queue(client):
    register(client)
    event=create_open_event(client)
    assert client.get(f"/api/events/{event['id']}/tickets").status_code==200  # organiser
    anon=TestClient(app)
    assert anon.get(f"/api/events/{event['id']}/tickets").status_code==401


def test_part_stock_cannot_become_negative(client):
    register(client)
    event=create_open_event(client)
    client.event_id=event["id"]
    tech=invite_technician(client,"parts-tech@example.com","Parts Tech")
    ticket=new_ticket(client,event["join_code"])
    tid=client.get(f"/api/events/{event['id']}/tickets").json()[0]["id"]
    queue_ticket(client,event["id"],tid)
    assert tech.post(f"/api/tickets/{tid}/claim").status_code==200
    part=client.post(f"/api/events/{event['id']}/parts",json={"part_name":"Fuse","quantity":1}).json()
    used=tech.post(f"/api/tickets/{tid}/parts",json={"part_id":part["id"],"quantity":1})
    assert used.status_code==201
    again=tech.post(f"/api/tickets/{tid}/parts",json={"part_id":part["id"],"quantity":1})
    assert again.status_code==409
    inventory=client.get(f"/api/events/{event['id']}/parts").json()
    assert inventory[0]["quantity_available"]==0


def test_five_failed_logins_trigger_temporary_lockout(client):
    register(client)
    client.post("/api/auth/logout")
    for _ in range(5):
        r=client.post("/api/auth/login",json={"email":"owner@example.com","password":"wrong"})
        assert r.status_code==401
    locked=client.post("/api/auth/login",json={"email":"owner@example.com","password":"StrongPassword!2026"})
    assert locked.status_code==429


def test_staff_and_visitor_websockets_receive_committed_ticket_updates(client):
    register(client)
    event=create_open_event(client)
    with client.websocket_connect(f"/ws/events/{event['id']}") as event_ws:
        assert event_ws.receive_json()["type"]=="connected"
        ticket=new_ticket(client,event["join_code"])
        event_update=event_ws.receive_json()
        assert event_update["type"]=="ticket.created"
        assert event_update["ticket"]["ticket_number"]==ticket["ticket_number"]

        with client.websocket_connect(f"/ws/tickets/{ticket['ticket_number']}?token={ticket['tracking_token']}") as visitor_ws:
            assert visitor_ws.receive_json()["type"]=="connected"
            tid=client.get(f"/api/events/{event['id']}/tickets").json()[0]["id"]
            changed=client.post(f"/api/tickets/{tid}/transition",json={"status":"triaged","expected_version":1,"note":"A volunteer is reviewing your item.","visitor_message":True})
            assert changed.status_code==200
            visitor_update=visitor_ws.receive_json()
            assert visitor_update["type"]=="ticket.updated"
            assert visitor_update["ticket"]["status"]=="triaged"


def test_organiser_cannot_claim_and_technician_cannot_update_unassigned_ticket(client):
    register(client)
    event=create_open_event(client)
    ticket=new_ticket(client,event["join_code"])
    tid=client.get(f"/api/events/{event['id']}/tickets").json()[0]["id"]
    queue_ticket(client,event["id"],tid)
    assert client.post(f"/api/tickets/{tid}/claim").status_code==403
    client.event_id=event["id"]
    tech=invite_technician(client,"unassigned@example.com","Unassigned Tech")
    denied=tech.post(f"/api/tickets/{tid}/transition",json={"status":"diagnosing","expected_version":3})
    assert denied.status_code==403
