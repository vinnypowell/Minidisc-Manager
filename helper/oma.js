// Sony .oma files (OpenMG audio), shared by himd_helper.js (Hi-MD discs) and netmd_helper.js (standard discs). Only unprotected files
// are accepted: nothing here removes copy protection. The layout is an optional 'ea3' tag (like ID3v2), then a 96-byte 'EA3' header
// (bytes 6-7 the protection id, byte 32 the codec, bytes 33-35 its settings), then the audio frames.
const fs = require('fs');
const path = require('path');

const RATES = [32000, 44100, 48000, 88200, 96000];

const syncsafe = (b, at) => ((b[at] & 0x7f) << 21) | ((b[at + 1] & 0x7f) << 14) | ((b[at + 2] & 0x7f) << 7) | (b[at + 3] & 0x7f);

function tagText(body) {
    if (body.length < 2) return '';
    const enc = body[0];
    let data = body.subarray(1), text;
    if (enc === 0) text = data.toString('latin1');
    else if (enc === 3) text = data.toString('utf8');
    else {                                                          // UTF-16, with a byte order mark (1) or big-endian (2)
        let big = enc === 2;
        if (data.length >= 2 && ((data[0] === 0xfe && data[1] === 0xff) || (data[0] === 0xff && data[1] === 0xfe))) { big = data[0] === 0xfe; data = data.subarray(2); }
        const copy = Buffer.from(data.subarray(0, data.length - (data.length % 2)));
        if (big) copy.swap16();
        text = copy.toString('utf16le');
    }
    return text.split('\u0000')[0].trim();
}

// Reads the header (and tags) of an .oma file without loading the audio.
// Returns {title, artist, album, protected, atrac}. atrac is null unless the audio is 44.1 kHz stereo ATRAC3 / ATRAC3plus, which a
// disc can store as it is: {name, codecId, codecInfo (5 bytes), frame, offset (where the frames start), bytes (whole frames only),
// frames, seconds, kbps}. Anything else (MP3 or PCM inside .oma, mono, other sample rates) has to be converted like any other file.
function readOma(file) {
    const name = path.basename(file);
    const bad = () => new Error(name + ' is not a readable .oma file.');
    const fd = fs.openSync(file, 'r');
    try {
        const size = fs.fstatSync(fd).size;
        const at = (pos, len) => { const b = Buffer.alloc(len); return b.subarray(0, fs.readSync(fd, b, 0, len, pos)); };
        const out = { title: '', artist: '', album: '', protected: false, atrac: null };
        let pos = 0;
        const first = at(0, 10);
        if (first.length === 10 && first.toString('latin1', 0, 3) === 'ea3') {
            const tagSize = syncsafe(first, 6);
            if (tagSize > 16 * 1024 * 1024 || 10 + tagSize >= size) throw bad();
            const tag = at(10, tagSize);
            for (let p = 0; p + 10 <= tag.length;) {
                const id = tag.toString('latin1', p, p + 4);
                if (!/^[A-Z0-9]{4}$/.test(id)) break;
                const len = first[3] >= 4 ? syncsafe(tag, p + 4) : tag.readUInt32BE(p + 4);
                const key = { TIT2: 'title', TPE1: 'artist', TALB: 'album' }[id];
                if (key) out[key] = tagText(tag.subarray(p + 10, p + 10 + len));
                p += 10 + len;
            }
            pos = 10 + tagSize + ((first[5] & 0x10) ? 10 : 0);      // flag 0x10: a 10-byte footer follows the tag
        }
        const h = at(pos, 96);
        if (h.length < 96 || h.toString('latin1', 0, 3) !== 'EA3') throw bad();
        const headerLen = h.readUInt16BE(4), eid = h.readUInt16BE(6);
        if (headerLen < 96) throw bad();
        if (eid !== 0xffff && eid !== 0xff80) { out.protected = true; return out; }
        const codec = h[32], params = (h[33] << 16) | (h[34] << 8) | h[35];
        if (codec !== 0 && codec !== 1) return out;
        const rate = RATES[(params >> 13) & 7];
        const frame = codec === 0 ? (params & 0x3ff) * 8 : (params & 0x3ff) * 8 + 8;
        const stereo = codec === 0 || ((params >> 10) & 7) === 2;     // ATRAC3 is always two channels
        const offset = pos + headerLen;
        const frames = frame ? Math.floor((size - offset) / frame) : 0;
        if (rate !== 44100 || !stereo || !frames) return out;
        const samples = codec === 0 ? 1024 : 2048;
        const kbps = Math.round(frame * 8 * rate / samples / 1000);
        out.atrac = { name: codec === 0 ? 'ATRAC3' : 'ATRAC3+', codecId: codec, codecInfo: Uint8Array.from([h[33], h[34], h[35], 0, 0]),
            frame, offset, frames, bytes: frames * frame, seconds: frames * samples / rate, kbps };
        return out;
    } finally {
        fs.closeSync(fd);
    }
}

// The frames of an ATRAC .oma file (what readOma().atrac describes), as their own Buffer.
function omaFrames(file, atrac) {
    const out = Buffer.alloc(atrac.bytes);
    const fd = fs.openSync(file, 'r');
    try {
        if (fs.readSync(fd, out, 0, atrac.bytes, atrac.offset) !== atrac.bytes) throw new Error(path.basename(file) + ' could not be read completely.');
    } finally {
        fs.closeSync(fd);
    }
    return out;
}

const PROTECTED_MESSAGE = 'This .oma file is copy-protected, so it cannot be added.';

module.exports = { readOma, omaFrames, PROTECTED_MESSAGE };
