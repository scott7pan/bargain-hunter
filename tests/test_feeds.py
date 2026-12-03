from bargain_hunter.data import feeds
from bargain_hunter.data.sec import norm_company, parse_13f_xml

VALID = {"ABC", "XYZ", "IT", "GROW", "BRK-B"}


def test_extract_tickers_patterns():
    assert feeds.extract_tickers("We like $ABC and (NYSE: XYZ)", VALID) == ["ABC", "XYZ"]
    assert feeds.extract_tickers("Berkshire (NYSE: BRK.B)", VALID) == ["BRK-B"]
    assert feeds.extract_tickers("our (CEO) said", VALID) == []
    # bare (IT) needs two mentions when min_bare_count=2
    assert feeds.extract_tickers("the (IT) budget", VALID, min_bare_count=2) == []
    assert feeds.extract_tickers("Gartner (IT): IT is cheap", VALID, min_bare_count=2) == ["IT"]


def test_parse_rss_and_atom():
    rss = (b"<rss><channel><item><title>T1</title><link>http://a</link>"
           b"<pubDate>Tue, 01 Dec 2026 12:00:00 GMT</pubDate><description>&lt;p&gt;hi&lt;/p&gt;</description>"
           b"</item></channel></rss>")
    it = feeds.parse_feed(rss, "s")[0]
    assert it.title == "T1" and it.published.isoformat() == "2026-12-01" and "hi" in it.summary
    atom = (b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>T2</title><link href="http://b"/>'
            b"<updated>2026-11-30T10:00:00Z</updated></entry></feed>")
    it = feeds.parse_feed(atom, "s")[0]
    assert it.link == "http://b" and it.published.isoformat() == "2026-11-30"
    assert feeds.parse_feed(b"not xml", "s") == []


def test_13f_parsing_and_names():
    xml = (b'<informationTable xmlns="http://www.sec.gov/edgar/document/thirteenf/informationtable">'
           b"<infoTable><nameOfIssuer>APPLE INC</nameOfIssuer><titleOfClass>COM</titleOfClass>"
           b"<cusip>037833100</cusip><value>1000</value><shrsOrPrnAmt><sshPrnamt>10</sshPrnamt></shrsOrPrnAmt>"
           b"</infoTable><infoTable><nameOfIssuer>APPLE INC</nameOfIssuer><cusip>037833100</cusip>"
           b"<value>50</value><shrsOrPrnAmt><sshPrnamt>1</sshPrnamt></shrsOrPrnAmt><putCall>Put</putCall>"
           b"</infoTable></informationTable>")
    rows = parse_13f_xml(xml)
    assert len(rows) == 2 and rows[0]["cusip"] == "037833100" and rows[1]["put_call"] == "Put"
    assert norm_company("Berkshire Hathaway Inc. /DE/") == norm_company("BERKSHIRE HATHAWAY INC DEL")
    assert norm_company("Apple Inc.") == "APPLE"
