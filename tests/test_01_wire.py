"""Chapter 1: the wire protocol."""
import struct
import time

from talk import ServerError
from tests.harness import Lesson

HELLO = b"user\0nightowl\0database\0nightowl\0\0"
SSL, GSS, CANCEL = 80877103, 80877104, 80877102


def query(sql):
    return b"Q" + struct.pack("!i", len(sql) + 5) + sql + b"\0"


class Wire(Lesson):
    def test_select_1(self):
        answer, = self.client().ask("SELECT 1")
        self.assertEqual((answer.names, answer.types), (["?column?"], [23]))
        self.assertEqual((answer.rows, answer.tag), ([["1"]], "SELECT 1"))

    def test_another_number_and_lower_case(self):
        c = self.client()
        self.assertEqual(c.rows("select 42;"), [["42"]])
        self.assertEqual(c.ask("SELECT 42")[0].tag, "SELECT 1", "the tag counts rows")

    def test_the_answer_has_exactly_the_right_bytes(self):
        c = self.client()
        c.send(b"Q", b"SELECT 1;\0")
        expected = (b"T\0\0\0\x21\0\x01?column?\0\0\0\0\0\0\0\0\0\0\x17\0\x04\xff\xff\xff\xff\0\0"
                    b"D\0\0\0\x0b\0\x01\0\0\0\x011"
                    b"C\0\0\0\x0dSELECT 1\0"
                    b"Z\0\0\0\x05I")
        self.assertEqual(c.exactly(len(expected)), expected)

    def test_the_settings_psql_looks_at(self):
        settings = self.client().settings
        self.assertEqual(settings["client_encoding"], "UTF8")
        self.assertEqual(settings["standard_conforming_strings"], "on")
        self.assertRegex(settings["server_version"], r"^\d+")

    def test_no_to_encryption_and_then_hello(self):
        c = self.client(greet=False)
        for code in (GSS, SSL):
            c.send(b"", struct.pack("!i", code))
            self.assertEqual(c.exactly(1), b"N")
        c.start(user="nightowl")
        self.assertEqual(c.rows("SELECT 1"), [["1"]])

    def test_bytes_that_arrive_one_by_one(self):
        c = self.client(greet=False)
        hello = struct.pack("!ii", len(HELLO) + 8, 3 << 16) + HELLO
        for byte in hello:
            c.sock.sendall(bytes([byte]))
        for _ in c.until_ready():
            pass
        for byte in query(b"SELECT 7"):
            c.sock.sendall(bytes([byte]))
            time.sleep(0.002)
        self.assertEqual(c.answers()[0].rows, [["7"]])

    def test_many_queries_in_one_packet(self):
        c = self.client()
        c.sock.sendall(b"".join(query(b"SELECT %d" % n) for n in range(300)))
        for n in range(300):
            self.assertEqual(c.answers()[0].rows, [[str(n)]])

    def test_an_error_does_not_end_the_connection(self):
        c = self.client()
        self.fails("42601", c, "SELEC 1")
        self.assertEqual(c.state, "I")
        self.assertEqual(c.rows("SELECT 2"), [["2"]])

    def test_an_empty_query(self):
        c = self.client()
        for nothing in ("", ";", " \n ; "):
            c.send(b"Q", nothing.encode() + b"\0")
            self.assertEqual([c.read(), c.read()], [(b"I", b""), (b"Z", b"I")])

    def test_a_query_that_is_not_utf8(self):
        c = self.client()
        c.send(b"Q", b"SELECT \xff\xfe\0")
        with self.assertRaises(ServerError) as caught:
            c.answers()
        self.assertEqual(caught.exception.code, "22021")
        self.assertEqual(c.rows("SELECT 3"), [["3"]])

    def test_a_quiet_client_does_not_hold_up_the_others(self):
        quiet, half_way = self.client(), self.client(greet=False)
        half_way.sock.sendall(b"\0\0")
        self.assertEqual(self.client(timeout=3).rows("SELECT 5"), [["5"]])
        self.assertEqual(quiet.rows("SELECT 6"), [["6"]])

    def test_goodbye_closes_the_connection(self):
        c = self.client()
        c.send(b"X")
        self.assertEqual(c.stream.read(1), b"")

    def test_a_client_that_vanishes(self):
        for _ in range(5):
            c = self.client()
            c.sock.sendall(query(b"SELECT 1")[:6])
            c.close()
        self.assertEqual(self.client().rows("SELECT 1"), [["1"]])

    def test_a_newer_client_hears_that_we_speak_3_0(self):
        c = self.client(greet=False)
        c.send(b"", struct.pack("!i", (3 << 16) + 2) + b"user\0nightowl\0_pq_.owl\0x\0\0")
        self.assertEqual(c.read(), (b"v", struct.pack("!ii", 3 << 16, 1) + b"_pq_.owl\0"))
        for _ in c.until_ready():
            pass
        self.assertEqual(c.rows("SELECT 1"), [["1"]])

    def test_an_ancient_client_is_turned_away(self):
        with self.assertRaises(ServerError) as caught:
            self.client(greet=False).start(version=2 << 16, user="nightowl")
        self.assertEqual((caught.exception.code, caught.exception.severity), ("0A000", "FATAL"))

    def test_a_cancel_request_gets_no_answer(self):
        c = self.client(greet=False)
        c.send(b"", struct.pack("!iii", CANCEL, 1, 2))
        self.assertEqual(c.stream.read(1), b"")

    def test_queries_in_several_parts_are_refused_politely(self):
        c = self.client()
        c.send(b"P", b"\0SELECT 1\0\0\0")
        c.send(b"B", b"\0\0\0\0\0\0\0\0")
        c.send(b"E", b"\0\0\0\0\0")
        c.send(b"S")
        with self.assertRaises(ServerError) as caught:
            c.answers()
        self.assertEqual(caught.exception.code, "0A000")
        self.assertEqual(c.rows("SELECT 1"), [["1"]])

    def test_a_nonsense_length_ends_only_that_connection(self):
        for size in (0, 3, 2_000_000_000, -5):
            c = self.client()
            c.sock.sendall(b"Q" + struct.pack("!i", size))
            with self.assertRaises((ServerError, ConnectionError)):
                c.answers()
        self.assertEqual(self.client().rows("SELECT 1"), [["1"]])
