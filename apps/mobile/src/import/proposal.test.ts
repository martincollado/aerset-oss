// SPDX-License-Identifier: AGPL-3.0-or-later
import { confirmBody, isConfirmable, readProposal } from './proposal';

/**
 * THE PROPOSAL, read out of the untyped dictionary the contract publishes.
 *
 * `FlightImportJobOut.proposal` really is a bare `dict` on the API's model, so
 * `openapi-typescript` cannot invent a shape for it and `tsc` cannot watch this
 * seam. What watches it is this file: the field NAMES are the API's
 * (`djilog.DjiFlightSummary` plus `logbook.py::complete_the_dji_proposal`), and a
 * rename on that side has to show up here as a red test rather than as a card
 * that quietly stops printing a date.
 */
const RAW = {
  source: 'DJI',
  flown_on: '2026-05-31',
  start_time: '12:30:00',
  end_time: '12:48:00',
  duration_min: 18,
  place: 'Santander (Cantabria)',
  place_source: 'location',
  times_zone: 'Europe/Madrid',
  aircraft_name: 'Mini 3 Pro',
  aircraft_sn: '0X8ZK6600FGHIJ',
  equipment_id: 'eq-1',
  track_points: 118,
  polyline: 'abc',
  max_altitude_m: 120,
};

describe('reading a proposal', () => {
  it('takes the eight facts the card prints, by the API’s own names', () => {
    expect(readProposal(RAW)).toEqual({
      flownOn: '2026-05-31',
      startTime: '12:30:00',
      endTime: '12:48:00',
      durationMin: 18,
      place: 'Santander (Cantabria)',
      placeSource: 'location',
      aircraftName: 'Mini 3 Pro',
      equipmentId: 'eq-1',
      trackPoints: 118,
      timesZone: 'Europe/Madrid',
    });
  });

  it('answers null for everything when there is no proposal at all', () => {
    // A queued job has none, and this must not throw on the poll's own path.
    const empty = readProposal(null);
    expect(empty.flownOn).toBeNull();
    expect(empty.equipmentId).toBeNull();
    expect(empty.trackPoints).toBeNull();
  });

  it('reads an absent zone as «nothing was converted», not as UTC', () => {
    // Outside Spain's two zones the API converts nothing, and a time that IS UTC
    // and looks local is the one error nobody catches by reading.
    const proposal = readProposal({ ...RAW, times_zone: null });
    expect(proposal.timesZone).toBeNull();
    expect(proposal.startTime).toBe('12:30:00');
  });

  it('refuses a figure that is not finite instead of drawing it', () => {
    const proposal = readProposal({ ...RAW, duration_min: Number.NaN, track_points: '118' });
    expect(proposal.durationMin).toBeNull();
    expect(proposal.trackPoints).toBeNull();
  });
});

describe('confirming a proposal', () => {
  it('is confirmable when the record brought a date and the inventory matched', () => {
    expect(isConfirmable(readProposal(RAW), null)).toBe(true);
  });

  it('is NOT confirmable while the aircraft is still unanswered', () => {
    const proposal = readProposal({ ...RAW, equipment_id: null });
    expect(isConfirmable(proposal, null)).toBe(false);
    expect(isConfirmable(proposal, 'eq-9')).toBe(true);
  });

  it('is NOT confirmable with no date: `FlightIn` requires one', () => {
    expect(isConfirmable(readProposal({ ...RAW, flown_on: null }), 'eq-1')).toBe(false);
  });

  it('sends the proposal’s OWN values and not one measurement', () => {
    const body = confirmBody(readProposal(RAW), 'eq-1');
    expect(body).toEqual({
      equipment_id: 'eq-1',
      flown_on: '2026-05-31',
      start_time: '12:30:00',
      end_time: '12:48:00',
      // Sent explicitly, so the record's airborne minutes win over clock
      // arithmetic that disagrees the moment a flight crosses midnight.
      duration_min: 18,
      place: 'Santander (Cantabria)',
    });
    // `confirm_flight_import` refuses the whole provenance block from the body and
    // takes it off the job. Sending it would be sending what the API is right to
    // ignore — and the day it stopped ignoring it, a client could write a track no
    // file ever measured.
    expect(body).not.toHaveProperty('log');
    expect(JSON.stringify(body)).not.toContain('polyline');
    expect(JSON.stringify(body)).not.toContain('max_altitude_m');
  });

  it('asks for nothing a record cannot know', () => {
    const body = confirmBody(readProposal(RAW), 'eq-1');
    // ADR-026's consequence: the shoot, the activity, the pilot and the notes are
    // written in the studio. A phone that demanded a shoot before it would save a
    // flight would be a phone that stops flights being written down.
    for (const key of ['shoot_id', 'activity', 'pilot_name', 'notes']) {
      expect(body).not.toHaveProperty(key);
    }
  });
});
