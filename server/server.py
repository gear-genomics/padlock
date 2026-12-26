#! /usr/bin/env python

import os
import errno
import uuid
import re
import subprocess
import json
import gzip
import zlib
import shutil
import threading
from flask import Flask, send_file, request, jsonify
from flask_cors import CORS, cross_origin
from werkzeug.utils import secure_filename
from werkzeug.exceptions import HTTPException

app = Flask(__name__)
CORS(app)
PADLOCKWS = os.path.dirname(os.path.abspath(__file__))

app.config['PADLOCK'] = os.path.join(PADLOCKWS, "..")
app.config['UPLOAD_FOLDER'] = os.path.join(app.config['PADLOCK'], "data")
app.config['MAX_CONTENT_LENGTH'] = 8 * 1024 * 1024   #maximum of 8MB
app.config['MAX_FORM_MEMORY_SIZE'] = 8 * 1024 * 1024

# Maximum runtime of one dicey run in seconds
DICEY_TIMEOUT = int(os.environ.get('PADLOCK_TIMEOUT', '1800'))
# Maximum number of genes or sequences per request
MAX_GENES = 1000
# Maximum number of dicey runs at the same time
MAX_JOBS = int(os.environ.get('PADLOCK_MAX_JOBS', '4'))
jobSlots = threading.BoundedSemaphore(MAX_JOBS)
# Maximum size of a compressed result in bytes that is sent to the browser
MAX_RESULT_SIZE = 32 * 1024 * 1024


class InputError(Exception):
    pass


@app.errorhandler(InputError)
def handle_input_error(e):
    return jsonify(errors = [{"title": str(e)}]), 400


@app.errorhandler(HTTPException)
def handle_http_error(e):
    return jsonify(errors = [{"title": e.name + ": " + e.description}]), e.code


def allowed_file(filename):
   return '.' in filename and filename.rsplit('.', 1)[1].lower() in set(['tsv'])

uuid_re = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z')
def is_valid_uuid(s):
   return uuid_re.match(s) is not None


genome_re = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._\-]*\.fa\.gz\Z')
def genomePath(name):
    if name == '' or name == '0':
        raise InputError("Please select a genome!")
    if genome_re.match(name) is None:
        raise InputError("Unknown genome!")
    genome = os.path.join(app.config['PADLOCK'], "fm", name)
    if not os.path.isfile(genome):
        raise InputError("Unknown genome!")
    gtfname = genome[:-len('.fa.gz')] + '.gtf.gz'
    if not os.path.isfile(gtfname):
        raise InputError("There is no gene annotation available for this genome!")
    return genome, gtfname


def intParam(key, label, default, minval, maxval):
    if key not in request.form:
        return default
    txt = request.form[key].strip()
    if re.match(r'^-?\d{1,9}\Z', txt) is None:
        raise InputError(label + " must be an integer!")
    val = int(txt)
    if val < minval or val > maxval:
        raise InputError(label + " needs to be in the interval [" + str(minval) + ", " + str(maxval) + "]!")
    return val


def boolParam(key):
    return request.form.get(key, 'false') == 'true'


def dnaParam(key, label, default, allowEmpty):
    seq = request.form.get(key, default).strip().upper()
    if len(seq) > 200 or re.match(r'^[ACGT]*\Z', seq) is None:
        raise InputError(label + " needs to be a DNA sequence (A, C, G, T) of at most 200 nucleotides!")
    if seq == '' and not allowEmpty:
        raise InputError(label + " is missing!")
    return seq


def nameParam(key, label, default):
    val = request.form.get(key, default).strip()
    if re.match(r'^[A-Za-z0-9][A-Za-z0-9_.\-]{0,49}\Z', val) is None:
        raise InputError(label + " is invalid!")
    return val


def loadResult(filename):
    if not os.path.isfile(filename) or os.path.getsize(filename) > MAX_RESULT_SIZE:
        return None
    try:
        with gzip.open(filename) as f:
            datajs = json.loads(f.read())
    except (OSError, EOFError, ValueError, zlib.error):
        return None
    if not isinstance(datajs, dict) or not isinstance(datajs.get("data"), dict):
        return None
    if not isinstance(datajs.get("errors"), list):
        datajs["errors"] = []
    meta = datajs.get("meta")
    if isinstance(meta, dict):
        for key in ("genome", "outfile", "infile", "barcodes", "gtf", "jsonfile"):
            if isinstance(meta.get(key), str):
                meta[key] = os.path.basename(meta[key])
    return datajs


def stderrLines(errfile):
    lines = []
    if os.path.isfile(errfile):
        with open(errfile, "r", errors="replace") as err:
            for line in err.read(20000).split('\n'):
                line = re.sub(r'/[^\s:]*/', '', line).strip()
                if line != '' and line not in lines:
                    lines.append(line)
    if len(lines) > 20:
        lines = lines[:20] + ["... " + str(len(lines) - 20) + " more messages"]
    return lines


@app.route('/api/v1/download/<uuid>/<ext>')
def download(uuid, ext):
    if is_valid_uuid(uuid):
        filename = "padlock_" + uuid + "." + ext
        if allowed_file(filename):
            sf = os.path.join(app.config['UPLOAD_FOLDER'], uuid[0:2])
            if os.path.isfile(os.path.join(sf, filename)):
                return send_file(os.path.join(sf, filename), download_name=filename)
    return "File does not exist!", 404

@app.route('/api/v1/upload', methods=['POST'])
def generate():
    # Gene names or FASTA sequences
    if 'geneText' not in request.form:
        raise InputError("Please provide a gene name!")
    geneData = request.form['geneText'].replace('\r\n', '\n').replace('\r', '\n')
    if geneData.strip() == '':
        raise InputError("Please provide a gene name!")
    isFasta = geneData.lstrip().startswith('>')
    nrec = sum(1 for line in geneData.split('\n') if ((line.startswith('>')) if isFasta else (line.strip() != '')))
    if nrec > MAX_GENES:
        raise InputError("At most " + str(MAX_GENES) + " genes or sequences are supported per request!")

    # Parameters
    armLength = intParam('armLength', "Arm length", 20, 10, 30)
    editDist = intParam('editDist', "Min. genome distance", 1, 0, 1)
    colorAmount = intParam('colorAmount', "Number of colors", 4, 2, 8)
    codeLength = intParam('codeLength', "Code length", 6, 2, 8)
    featGtf = nameParam('featGtf', "Feature identifier", "exon")
    attrGtf = nameParam('attrGtf', "Attribute identifier", "gene_id")
    anchorSeq = dnaParam('anchorSeq', "Anchor sequence", 'TGCGTCTATTTAGTGGAGCC', False)
    spacerLeft = dnaParam('spacerLeft', "Left spacer", 'TCCTC', True)
    spacerRight = dnaParam('spacerRight', "Right spacer", 'TCTTT', True)
    genome, gtfname = genomePath(request.form.get('genome', ''))
    flags = ''
    if boolParam('hamming'):
        flags += 'n'
    if boolParam('overlap'):
        flags += 'v'
    if boolParam('probe'):
        flags += 'p'
    if boolParam('absent'):
        flags += 'e'

    # Get subfolder
    uuidstr = str(uuid.uuid4())
    sf = os.path.join(app.config['UPLOAD_FOLDER'], uuidstr[0:2])
    os.makedirs(sf, exist_ok=True)

    # Barcodes and color codes
    barpath = os.path.join(PADLOCKWS, "../barcodes/colors" + str(colorAmount) + "length" + str(codeLength) + ".fa.gz")
    uploaded = None
    if 'barcodeFile' in request.files:
        fexp = request.files['barcodeFile']
        if fexp.filename != '':
            barpath = os.path.join(sf, "padlock_" + uuidstr + "_" + secure_filename(fexp.filename))
            fexp.save(barpath)
            uploaded = barpath
    if not os.path.isfile(barpath):
        raise InputError("Barcode file does not exist!")

    ffaname = os.path.join(sf, "padlock_" + uuidstr + ".gene.lst")
    with open(ffaname, "w") as geneFile:
        geneFile.write(geneData)
        if not geneData.endswith('\n'):
            geneFile.write('\n')

    # Run dicey
    jsonfile = os.path.join(sf, "padlock_" + uuidstr + ".json.gz")
    outfile = os.path.join(sf, "padlock_" + uuidstr + ".tsv")
    logfile = os.path.join(sf, "padlock_" + uuidstr + ".log")
    errfile = os.path.join(sf, "padlock_" + uuidstr + ".err")
    cmd = ['dicey', 'padlock']
    if flags != '':
        cmd.append('-' + flags)
    cmd += ['-a', anchorSeq, '-l', spacerLeft, '-r', spacerRight, '-d', str(editDist), '-m', str(armLength), '-g', genome, '-t', gtfname, '-u', attrGtf, '-f', featGtf, '-j', jsonfile, '-o', outfile, '-i', os.path.join(PADLOCKWS, "../primer3_config/"), '-b', barpath, ffaname]
    if not jobSlots.acquire(blocking=False):
        os.remove(ffaname)
        if uploaded is not None:
            os.remove(uploaded)
        return jsonify(errors = [{"title": "The server is busy, please try again in a few minutes."}]), 503
    try:
        with open(logfile, "w") as log, open(errfile, "w") as err:
            return_code = subprocess.run(cmd, stdout=log, stderr=err, timeout=DICEY_TIMEOUT).returncode
    except subprocess.TimeoutExpired:
        with open(errfile, "a") as err:
            err.write("Error: Timeout\n")
        return jsonify(errors = [{"title": "The padlock design exceeded the maximum runtime, please use fewer genes."}]), 400
    except OSError as e:
        if e.errno == errno.ENOENT:
            return jsonify(errors = [{"title": "Binary dicey not found!"}]), 400
        else:
            return jsonify(errors = [{"title": "OSError " + str(e.errno) + " running binary dicey!"}]), 400
    finally:
        jobSlots.release()
        if uploaded is not None and os.path.isfile(uploaded):
            os.remove(uploaded)

    messages = [{"title": line} for line in stderrLines(errfile)]
    datajs = loadResult(jsonfile) if return_code == 0 else None
    if datajs is None:
        if not messages:
            messages = [{"title": "Error in running dicey."}]
        return jsonify(errors = messages), 400
    datajs["errors"] = messages + datajs["errors"]
    datajs['uuid'] = uuidstr
    datajs['url'] = "download/" + uuidstr
    return jsonify(datajs), 200


@app.route('/api/v1/results/<uuid>', methods = ['GET', 'POST'])
def results(uuid):
    if is_valid_uuid(uuid):
        sf = os.path.join(app.config['UPLOAD_FOLDER'], uuid[0:2])
        datajs = loadResult(os.path.join(sf, "padlock_" + uuid + ".json.gz"))
        if datajs is not None:
            datajs["errors"] = [{"title": line} for line in stderrLines(os.path.join(sf, "padlock_" + uuid + ".err"))] + datajs["errors"]
            datajs['uuid'] = uuid
            datajs['url'] = "download/" + uuid
            return jsonify(datajs), 200
    return jsonify(errors = [{"title": "Link outdated or invalid!"}]), 400


@app.route('/api/v1/genomeindex', methods=['POST'])
@cross_origin(origin='*')
def genomeind():
    fmdir = os.path.join(PADLOCKWS, "../fm")
    try:
        with open(os.path.join(fmdir, "genomeindexindex.json")) as f:
            genomes = json.load(f)
    except (OSError, ValueError):
        return jsonify(errors = [{"title": "Genome list is not available!"}]), 500
    avail = []
    for g in genomes:
        name = g.get("file", "") if isinstance(g, dict) else ""
        if genome_re.match(name) is not None and os.path.isfile(os.path.join(fmdir, name)) and os.path.isfile(os.path.join(fmdir, name[:-len('.fa.gz')] + '.gtf.gz')):
            avail.append(g)
    return jsonify(avail), 200


def missingFiles(needGtf):
    fmdir = os.path.join(app.config['PADLOCK'], "fm")
    missing = []
    if shutil.which('dicey') is None:
        missing.append("dicey")
    try:
        with open(os.path.join(fmdir, "genomeindexindex.json")) as f:
            genomes = json.load(f)
    except (OSError, ValueError):
        return missing + ["genomeindexindex.json"]
    for g in genomes:
        name = g.get("file", "") if isinstance(g, dict) else ""
        if genome_re.match(name) is None:
            continue
        base = name[:-len('.gz')]
        needed = [name, name + '.fai', name + '.gzi', base + '.fmi']
        if needGtf:
            if not os.path.isfile(os.path.join(fmdir, name[:-len('.fa.gz')] + '.gtf.gz')):
                continue
        for fn in needed:
            if not os.path.isfile(os.path.join(fmdir, fn)):
                missing.append(fn)
    return missing


@app.route('/api/v1/health', methods=['GET'])
def health():
    missing = missingFiles(True)
    if missing:
        return jsonify(status="ERROR", missing=missing), 503
    return jsonify(status="OK")

if __name__ == '__main__':
    app.run(host = os.environ.get('PADLOCK_HOST', '0.0.0.0'), port=3300, debug = False, threaded=True)
