"""Same picture, same description: fingerprints, matching across files, copying (ADR 18)."""

from __future__ import annotations

from pathlib import Path

import pikepdf
import pytest
from PIL import Image

from a11y_engine.pictures import (
    Fingerprint,
    Picture,
    fingerprint_image,
    fingerprint_regions,
    groups,
    same,
    same_picture,
)
from tests.test_api import H, env, upload  # noqa: F401  (fixture)


def seal(
    size: int = 48, tint: tuple[int, int, int] = (20, 40, 120), variant: int = 0
) -> Image.Image:
    """A picture with structure: rings and a cross, like a small town seal."""
    im = Image.new("RGB", (size, size), "white")
    px = im.load()
    assert px is not None
    c = size / 2
    for y in range(size):
        for x in range(size):
            r = ((x - c) ** 2 + (y - c) ** 2) ** 0.5 / size
            ring = int(r * 10 + variant) % 2 == 0 and r < 0.48
            cross = abs(x - c) < size / 12 or abs(y - c) < size / 12
            if variant == 2:
                cross = abs(x - y) < size / 10
            if ring or (cross and r < 0.3):
                px[x, y] = tint
    return im


def chart(size: int = 48) -> Image.Image:
    im = Image.new("RGB", (size, size), "white")
    px = im.load()
    assert px is not None
    for i, h in enumerate((10, 30, 20, 40)):
        for x in range(4 + i * 11, 12 + i * 11):
            for y in range(size - h, size):
                px[x, y] = (200, 60, 30)
    return im


def test_same_picture_at_another_size_matches() -> None:
    a = fingerprint_image(seal(48))
    b = fingerprint_image(seal(48).resize((96, 96), Image.Resampling.BICUBIC))
    assert a and b and same_picture(a, b)
    decoded = Fingerprint.decode(a.encode())
    assert decoded == a


def test_different_pictures_do_not_match() -> None:
    a = fingerprint_image(seal(48))
    assert a is not None
    for other in (chart(48), seal(48, variant=1), seal(48, variant=2), seal(48, tint=(200, 0, 0))):
        b = fingerprint_image(other)
        assert b is not None and not same_picture(a, b)
    wide = fingerprint_image(seal(48).resize((96, 48)))
    assert wide is not None and not same_picture(a, wide)  # another shape


def test_flat_and_tiny_pictures_get_no_fingerprint() -> None:
    assert fingerprint_image(Image.new("RGB", (40, 40), (200, 200, 200))) is None
    assert fingerprint_image(Image.new("RGB", (2, 2), "black")) is None
    assert Fingerprint.decode("p0:1:0:00") is None and Fingerprint.decode("junk") is None


def test_text_inside_pictures_must_agree() -> None:
    fp = fingerprint_image(seal())
    assert fp is not None
    a = Picture(id="a", kind="plan", page=0, bbox=(0, 0, 1, 1), height=1, print=fp.encode())
    b = Picture(**{**a.__dict__, "id": "b"})
    assert same(a, b)
    a.text, b.text = "Cheryl L. Johnson, Clerk", "Kevin F. McCumber, Clerk"
    assert not same(a, b)
    b.text = "Cheryl L. Johnson,  Clerk"
    assert same(a, b)
    assert groups([("a", a.print), ("b", b.print), ("c", "")]) == {"a": ["b"], "b": ["a"]}


def picture_pdf(
    path: Path, pages: list[list[tuple[Image.Image, tuple[float, float, float, float]]]]
) -> Path:
    """Untagged PDF with a line of text and the given pictures on each page."""
    pdf = pikepdf.new()
    font = pdf.make_indirect(
        pikepdf.Dictionary(
            Type=pikepdf.Name.Font,
            Subtype=pikepdf.Name.Type1,
            BaseFont=pikepdf.Name.Helvetica,
            Encoding=pikepdf.Name.WinAnsiEncoding,
        )
    )
    for n, items in enumerate(pages):
        xobjects = pikepdf.Dictionary()
        ops = [f"BT /F1 12 Tf 72 740 Td (Notice of public hearing, page {n + 1}) Tj ET"]
        for i, (im, (x0, y0, x1, y1)) in enumerate(items):
            img = pikepdf.Stream(pdf, im.convert("RGB").tobytes())
            img.Type, img.Subtype = pikepdf.Name.XObject, pikepdf.Name.Image
            img.Width, img.Height, img.BitsPerComponent = im.width, im.height, 8
            img.ColorSpace = pikepdf.Name.DeviceRGB
            xobjects[f"/Im{i}"] = img
            ops.append(f"q {x1 - x0} 0 0 {y1 - y0} {x0} {y0} cm /Im{i} Do Q")
        page = pdf.add_blank_page(page_size=(612, 792))
        page.obj.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font), XObject=xobjects)
        page.obj.Contents = pdf.make_stream("\n".join(ops).encode("latin-1"))
    pdf.save(path)
    return path


def test_fingerprints_from_the_page(tmp_path: Path) -> None:
    pdf = picture_pdf(
        tmp_path / "a.pdf",
        [[(seal(48), (72, 600, 172, 700)), (chart(), (300, 600, 400, 700))]],
    )
    other = picture_pdf(tmp_path / "b.pdf", [[(seal(48), (400, 100, 460, 160))]])
    a = fingerprint_regions(pdf, [(0, (72, 600, 172, 700), 792), (0, (300, 600, 400, 700), None)])
    b = fingerprint_regions(other, [(0, (400, 100, 460, 160), None), (0, (1, 1, 3, 3), None)])
    assert all(a) and b[0] and b[1] == ""  # too small for a fingerprint
    fa = [Fingerprint.decode(x) for x in a]
    fb = Fingerprint.decode(b[0])
    assert fa[0] and fa[1] and fb
    assert same_picture(fa[0], fb) and not same_picture(fa[1], fb)
    assert fingerprint_regions(pdf, [(5, (72, 600, 172, 700), None)]) == [""]  # no such page


@pytest.fixture
def two_files(env, tmp_path: Path):  # noqa: F811
    """Two files of one client with the seal (twice in the first) and one file of another."""
    client, store, storage = env
    first = picture_pdf(
        tmp_path / "agenda.pdf",
        [
            [(seal(48), (72, 640, 152, 720)), (chart(), (300, 400, 420, 520))],
            [(seal(48), (72, 640, 152, 720))],
        ],
    )
    second = picture_pdf(tmp_path / "notice.pdf", [[(seal(96), (250, 650, 310, 710))]])
    town = store.create_client("Town", "hash-town", None, None).id
    elsewhere = store.create_client("Elsewhere", "hash-else", None, None).id
    ids = []
    for pdf, name, cid in (
        (first, "agenda.pdf", town),
        (second, "notice.pdf", town),
        (second, "other.pdf", elsewhere),
    ):
        key = upload(client, pdf.read_bytes())
        r = client.post("/v1/jobs", json={"upload_key": key, "file_name": name})
        assert r.json()["status"] == "awaiting_review", r.text
        ids.append(r.json()["id"])
        store.update(ids[-1], client_id=cid)
    return client, store, storage, ids


def figures(client, jid: str) -> list[dict]:
    plan = client.get(f"/v1/review/jobs/{jid}", headers=H).json()["plan"]
    return [
        b | {"page": p["index"]}
        for p in plan["pages"]
        for b in p["blocks"]
        if b["role"] == "figure"
    ]


def test_copies_are_found_in_this_file_and_the_clients_other_files(two_files) -> None:
    client, _, storage, (agenda, notice, other) = two_files
    data = client.get(f"/v1/review/jobs/{agenda}", headers=H).json()
    figs = figures(client, agenda)
    seals = [f for f in figs if f["page"] == 1 or f["bbox"][0] < 100]
    assert len(seals) == 2
    same_pics = {s["id"]: s for s in data["same_pictures"]}
    first = same_pics[seals[0]["id"]]
    where = {(m["job_id"], m["id"]) for m in first["matches"]}
    assert (agenda, seals[1]["id"]) in where  # the copy on page 2
    assert any(j == notice for j, _ in where)  # the other file of the same client
    assert not any(j == other for j, _ in where)  # never another client's file
    chart_id = next(f["id"] for f in figs if f not in seals)
    assert chart_id not in same_pics
    assert storage.exists(f"plans/{agenda.replace('-', '')}-pictures.json")


def test_reviewer_copies_a_description_to_the_copies_they_pick(two_files) -> None:
    client, _, _, (agenda, notice, other) = two_files
    data = client.get(f"/v1/review/jobs/{agenda}", headers=H).json()
    seal_id = next(s["id"] for s in data["same_pictures"] if len(s["matches"]) >= 2)
    url = f"/v1/review/jobs/{agenda}/same-pictures"
    matches = next(s for s in data["same_pictures"] if s["id"] == seal_id)["matches"]
    targets = [{"job_id": m["job_id"], "id": m["id"]} for m in matches]
    # nothing to copy until a person has described the picture
    assert client.post(url, json={"id": seal_id, "targets": targets}, headers=H).status_code == 409
    edit = {"blocks": [{"id": seal_id, "alt": "Seal of the City of Riverside"}]}
    assert client.put(f"/v1/review/jobs/{agenda}/plan", json=edit, headers=H).status_code == 200
    chart_id = next(f["id"] for f in figures(client, agenda) if f["bbox"][0] > 200)
    other_fig = figures(client, other)[0]["id"]
    targets += [
        {"job_id": agenda, "id": chart_id},  # a different picture
        {"job_id": other, "id": other_fig},  # another client's file
    ]
    r = client.post(url, json={"id": seal_id, "targets": targets}, headers=H)
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["copied"]) == len(matches)
    assert any("not the same picture" in s for s in body["skipped"])
    assert any("not a file of the same client" in s for s in body["skipped"])
    notice_fig = figures(client, notice)[0]
    assert notice_fig["alt"] == "Seal of the City of Riverside" and notice_fig["confirmed"]
    assert notice_fig["alt_source"] == "reviewer"
    assert figures(client, other)[0]["alt_source"] == "placeholder"
    agenda_seals = [f for f in figures(client, agenda) if f["id"] != chart_id]
    assert all(f["alt"] == "Seal of the City of Riverside" for f in agenda_seals)
    # the copy shows up in the other file as described, and a second copy is skipped
    seen = client.get(f"/v1/review/jobs/{notice}", headers=H).json()["same_pictures"]
    assert seen and seen[0]["described"]
    again = client.post(url, json={"id": seal_id, "targets": targets[:1]}, headers=H).json()
    assert again["copied"] == [] and "already described" in again["skipped"][0]


def test_decoration_is_copied_as_decoration(two_files) -> None:
    client, _, _, (agenda, notice, _) = two_files
    data = client.get(f"/v1/review/jobs/{agenda}", headers=H).json()
    seal_id = next(s["id"] for s in data["same_pictures"] if len(s["matches"]) >= 2)
    edit = {"blocks": [{"id": seal_id, "decorative": True, "confirmed": True}]}
    assert client.put(f"/v1/review/jobs/{agenda}/plan", json=edit, headers=H).status_code == 200
    target = figures(client, notice)[0]["id"]
    r = client.post(
        f"/v1/review/jobs/{agenda}/same-pictures",
        json={"id": seal_id, "targets": [{"job_id": notice, "id": target}]},
        headers=H,
    )
    assert r.status_code == 200 and len(r.json()["copied"]) == 1
    assert "decorative" in figures(client, notice)[0]["flags"]


def test_reviewer_sees_each_picture(two_files) -> None:
    client, _, _, (agenda, _, _) = two_files
    fig = figures(client, agenda)[0]["id"]
    r = client.get(f"/v1/review/jobs/{agenda}/pictures/{fig}", headers=H)
    assert r.status_code == 200 and r.content.startswith(b"\x89PNG")
    assert client.get(f"/v1/review/jobs/{agenda}/pictures/{fig}").status_code == 401
    assert client.get(f"/v1/review/jobs/{agenda}/pictures/zz", headers=H).status_code == 404
