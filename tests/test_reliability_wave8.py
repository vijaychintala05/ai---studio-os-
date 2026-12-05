"""Wave 8 reliability tests: atomic intake_core.store, ClamAV/OCR timeout handling, WhatsApp streaming cap."""
from __future__ import annotations

import subprocess
from unittest import mock

import pytest

from studioos import intake_core


def test_store_cleans_up_temp_file_on_write_error(tmp_path):
    with mock.patch('os.fsync', side_effect=OSError('simulated disk full')):
        with pytest.raises(OSError):
            intake_core.store(b'fictional receipt bytes', str(tmp_path))
    assert list(tmp_path.iterdir()) == []


def test_scanner_and_ocr_handle_subprocess_timeout(tmp_path):
    s = intake_core.Scanner(command='clamscan')
    with mock.patch('subprocess.run', side_effect=subprocess.TimeoutExpired('clamscan', 120)):
        assert s.scan(str(tmp_path / 'a.pdf')) == 'scan_error'

    ocr = intake_core.TesseractOcr(command='tesseract')
    with mock.patch('subprocess.run', side_effect=subprocess.TimeoutExpired('tesseract', 120)):
        with pytest.raises(intake_core.IntakeError):
            ocr.read(str(tmp_path / 'a.png'))


def test_whatsapp_rejects_oversized_payload_with_413(client):
    big = b'a' * 1_000_050
    r = client.post('/api/intake/whatsapp', content=big, headers={'Content-Type': 'application/json'})
    assert r.status_code == 413
