from sqlalchemy.engine import create_engine
# from sqlalchemy.ext.declarative.api import declarative_base
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm.session import sessionmaker
from sqlalchemy import not_, or_
from scripts.loading.database_session import get_session
from scripts.loading.go.gpad_config import curator_id, computational_created_by,  \
    go_db_code_mapping, go_ref_mapping, current_go_qualifier, email_receiver, \
    email_subject
import gzip
import sys
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

__author__ = 'sweng66'


allowed_go_qualifier_list = [
  "located in",
  "NOT located in",
  "acts upstream of, positive effect",
  "does NOT act upstream of, positive effect",
  "acts upstream of",
  "does NOT act upstream of",
  "colocalizes with",
  "does NOT colocalize with",
  "contributes to",
  "does NOT contribute to",
  "acts upstream of, negative effect",
  "does NOT act upstream of, negative effect",
  "is active in",
  "NOT active in",
  "enables",
  "does NOT enable",
  "part of",
  "NOT part of",
  "involved in",
  "NOT involved in",
  "acts upstream of or within",
  "does NOT act upstream of or within",
  "acts upstream of or within, positive effect",
  "does NOT act upstream of or within, positive effect",
  "acts upstream of or within, negative effect",
  "does NOT act upstream of or within, negative effect"
]


def send_email(subject, recipients, msg, sender_email, sender_password, reply_to):

    try:
        message = MIMEMultipart("alternative")
        message["Subject"] = subject
        message["From"] = sender_email
        message["To"] = recipients
        message.add_header('reply-to', reply_to)
        html_message = MIMEText(msg, "html")
        message.attach(html_message)

        server = smtplib.SMTP_SSL("smtp.gmail.com", 465)
        server.login(sender_email, sender_password)
        any_recipients_error = server.send_message(message)
        server.quit()

        if(len(any_recipients_error) > 0):
            error_message = ''
            for key in any_recipients_error:
                error_message = error_message + ' ' + key + ' ' + str(any_recipients_error[key]) + ' ;' + '\n'

            error_message = "Email sending unsuccessful for this recipients " + error_message
            return ("error", error_message)

        return ("success", "Email was successfully sent.")

    except smtplib.SMTPHeloError as e:
        return ("error", "The server didn't reply properly to the hello greeting. " + str(e))
    except smtplib.SMTPRecipientsRefused as e:
        return ("error", "The server rejected ALL recipients (no mail was sent). " + str(e))
    except smtplib.SMTPSenderRefused as e:
        return ("error", "The server didn't accept the sender's email. " + str(e))
    except smtplib.SMTPDataError as e:
        return ("error", "The server replied with an unexpected error. " + str(e))
    except Exception as e:
        return ("error", "Error occured while sending email. " + str(e))
    

def prepare_schema_connection(dbtype, dbhost, dbname, schema, dbuser, dbpass):
    class Base(object):
        __table_args__ = {'schema': schema, 'extend_existing':True}

    Base = declarative_base(cls=Base)
    Base.schema = schema
    metadata = Base.metadata
    engine_key = "%s://%s:%s@%s/%s" % (dbtype, dbuser, dbpass, dbhost, dbname)
    engine = create_engine(engine_key, pool_recycle=3600)
    Base.metadata.bind = engine
    session_maker = sessionmaker(bind=engine)

    return session_maker


def float_approx_equal(x, y, tol=1e-18, rel=1e-7):
    #http://code.activestate.com/recipes/577124-approximately-equal/
    if tol is rel is None:
        raise TypeError('cannot specify both absolute and relative errors are None')
    tests = []
    if tol is not None: tests.append(tol)
    if rel is not None: tests.append(rel*abs(x))
    assert tests
    return abs(x - y) <= max(tests)

def break_up_file(filename, delimeter='\t'):
    rows = []
    f = open(filename, 'r')
    for line in f:
        rows.append(line.split(delimeter))
    f.close()
    return rows

def is_number(str_value):
    try:
        int(str_value)
        return True
    except:
        return False

def get_sequence(parent_id, start, end, strand, sequence_library):
    if parent_id in sequence_library:
        residues = sequence_library[parent_id][start-1:end]
        if strand == '-':
            residues = reverse_complement(residues)
        return residues
    else:
        print('Parent not found: ' + parent_id)
        
def reverse_complement(residues):
    basecomplement = {'A': 'T', 'C': 'G', 'G': 'C', 'T': 'A', 't': 'a', 'a': 't', 'c': 'g', 'g': 'c', 'n': 'n', 'W': 'W', 'Y': 'R', 'R': 'Y', 'S': 'S', 'K':'M', 'M':'K', 'B':'V', 'D':'H', 'H':'D', 'V':'B', 'N':'N'}
    letters = list(residues)
    letters = [basecomplement[base] for base in letters][::-1]
    return ''.join(letters)


def get_dna_sequence_library(gff3_file, remove_spaces=False):
    id_to_sequence = {}
    on_sequence = False
    current_id = None
    current_sequence = []
    for line in gff3_file:
        line = line.replace("\r\n","").replace("\n", "")
        if not on_sequence and line.startswith('>'):
            on_sequence = True
        if line.startswith('>'):
            if current_id is not None:
                id_to_sequence[current_id] = ''.join(current_sequence)
            current_id = line[1:]
            if remove_spaces:
                current_id = current_id.split(' ')[0]
            current_sequence = []
        elif on_sequence:
            current_sequence.append(line)

    if current_id is not None:
        id_to_sequence[current_id] = ''.join(current_sequence)

    return id_to_sequence

def get_sequence_library_fsa(fsa_file):
    id_to_sequence = {}
    on_sequence = False
    current_id = None
    current_sequence = []
    for line in fsa_file:
        line = line.replace("\r\n","").replace("\n", "")
        if line.startswith('>'):
            if current_id is not None:
                id_to_sequence[current_id] = ''.join(current_sequence)
            current_id = line[1:]
            if '_' in current_id:
                current_id = current_id[0:current_id.index('_')]
            if ' ' in current_id:
                current_id = current_id[0:current_id.index(' ')]
            current_sequence = []
            on_sequence = True
        elif on_sequence:
            current_sequence.append(line)

    if current_id is not None:
        id_to_sequence[current_id] = ''.join(current_sequence)

    return id_to_sequence


def get_sequence_with_contig_library_fsa(fsa_file):
    id_to_sequence = {}
    on_sequence = False
    current_id = None
    current_sequence = []
    contig = None
    for line in fsa_file:
        line = line.replace("\r\n","").replace("\n", "")
        if line.startswith('>'):
            if current_id is not None:
                id_to_sequence[(current_id, contig)] = ''.join(current_sequence)
            current_id = line[1:]
            if '_' in current_id:
                current_id = current_id[0:current_id.index('_')]
            if ' ' in current_id:
                current_id = current_id[0:current_id.index(' ')]
            current_sequence = []
            on_sequence = True
            if "gi|" in line:
                items = line.split(" ")
                if "gi|" in items[2]:
                    contig = items[2].split("|")[3]
                if "gi|" in items[1]:
                    contig = items[1].split("|")[3]
        elif on_sequence:
            current_sequence.append(line)

    if current_id is not None:
        id_to_sequence[(current_id, contig)] = ''.join(current_sequence)

    return id_to_sequence


def get_ref_sequence_library_fsa(fsa_file):

    id_to_sequence = {}
    on_sequence = False
    current_id = None
    current_sequence = []
    header = None
    for line in fsa_file:
        line = line.replace("\r\n","").replace("\n", "")
        if line.startswith('>'):
            if current_id is not None:
                id_to_sequence[current_id] = (header, ''.join(current_sequence))
            current_id = line[1:]
            if '_' in current_id:
                current_id = current_id[0:current_id.index('_')]
            if ' ' in current_id:
                current_id = current_id[0:current_id.index(' ')]
            current_sequence = []
            on_sequence = True
            items = line.split(' Chr ')
            if '2-micron plasmid' in line:
                items = line.split(' 2-micron plasmid')
            items[1] = items[1].split(', Genome Release 64-2-1')[0]            
            items[1] = items[1].replace(' from ', ':')
            items[1] = items[1].replace('-', '..')
            header = items[0] + ' chr'
            if '2-micron plasmid' in line:
                header = items[0] + ' 2-micron plasmid'               
            header = header + items[1] + ' [Genome Release 64-2-1]'
                
        elif on_sequence:
            current_sequence.append(line)

    if current_id is not None:
        id_to_sequence[current_id] = (header, ''.join(current_sequence))

    return id_to_sequence

def get_protein_sequence_library_fsa(fsa_file):

    id_to_sequence = {}
    on_sequence = False
    current_id = None
    current_sequence = []
    header = None
    for line in fsa_file:
        line = line.replace("\r\n","").replace("\n", "")
        if line.startswith('>'):
            if current_id is not None:
                id_to_sequence[(current_id, header)] = ''.join(current_sequence)
            current_id = line[1:]
            if '_' in current_id:
                current_id = current_id[0:current_id.index('_')]
            if ' ' in current_id:
                current_id = current_id[0:current_id.index(' ')]
            current_sequence = []
            on_sequence = True
            items = line.split(' ')
            header = ' '.join(items[0:4])
        elif on_sequence:
            current_sequence.append(line)

    if current_id is not None:
        id_to_sequence[(current_id, header)] = ''.join(current_sequence)

    return id_to_sequence


def make_fasta_file_starter(filename):

    def fasta_file_starter():
        f = open(filename, 'r')
        on_sequence = False
        current_id = None
        header = None
        current_sequence = []
        for line in f:
            line = line.replace("\r\n","").replace("\n", "")
            if not on_sequence and line == '##FASTA':
                on_sequence = True
            elif line.startswith('>'):
                on_sequence = True
                if current_id is not None:
                    yield current_id, header, ''.join(current_sequence)
                current_id = line[1:]
                current_sequence = []
                header = line
            elif on_sequence:
                current_sequence.append(line)

        if current_id is not None:
            yield current_id, header, ''.join(current_sequence)
        f.close()
    return fasta_file_starter

def strain_order():

    return {
        'S288C':      1,
        'X2180-1A':   2,
        'SEY6210':    3,
        'W303':       4,
        'JK9-3d':     5,
        'FL100':      6,
        'CEN.PK':     7,
        'D273-10B':   8,
        'Sigma1278b': 9,
        'RM11-1a':    10,
        'SK1':        11,
        'Y55':        12
    }

def codon_table():

    return {   'TTT': 'F', 'TTC': 'F', 'TTA': 'L', 'TTG': 'L',
               'CTT': 'L', 'CTC': 'L', 'CTA': 'L', 'CTG': 'L',
               'ATT': 'I', 'ATC': 'I', 'ATA': 'I', 'ATG': 'M',
               'GTT': 'V', 'GTC': 'V', 'GTA': 'V', 'GTG': 'V',
               'TCT': 'S', 'TCC': 'S', 'TCA': 'S', 'TCG': 'S',
               'CCT': 'P', 'CCC': 'P', 'CCA': 'P', 'CCG': 'P',
               'ACT': 'T', 'ACC': 'T', 'ACA': 'T', 'ACG': 'T',
               'GCT': 'A', 'GCC': 'A', 'GCA': 'A', 'GCG': 'A',
               'TAT': 'Y', 'TAC': 'Y', 'TAA': '*', 'TAG': '*',
               'CAT': 'H', 'CAC': 'H', 'CAA': 'Q', 'CAG': 'Q',
               'AAT': 'N', 'AAC': 'N', 'AAA': 'K', 'AAG': 'K',
               'GAT': 'D', 'GAC': 'D', 'GAA': 'E', 'GAG': 'E',
               'TGT': 'C', 'TGC': 'C', 'TGA': '*', 'TGG': 'W',
               'CGT': 'R', 'CGC': 'R', 'CGA': 'R', 'CGG': 'R',
               'AGT': 'S', 'AGC': 'S', 'AGA': 'R', 'AGG': 'R',
               'GGT': 'G', 'GGC': 'G', 'GGA': 'G', 'GGG': 'G'  }

def codon_table():

    return {   'TTT': 'F', 'TTC': 'F', 'TTA': 'L', 'TTG': 'L',
               'CTT': 'L', 'CTC': 'L', 'CTA': 'L', 'CTG': 'L',
               'ATT': 'I', 'ATC': 'I', 'ATA': 'I', 'ATG': 'M',
               'GTT': 'V', 'GTC': 'V', 'GTA': 'V', 'GTG': 'V',
               'TCT': 'S', 'TCC': 'S', 'TCA': 'S', 'TCG': 'S',
               'CCT': 'P', 'CCC': 'P', 'CCA': 'P', 'CCG': 'P',
               'ACT': 'T', 'ACC': 'T', 'ACA': 'T', 'ACG': 'T',
               'GCT': 'A', 'GCC': 'A', 'GCA': 'A', 'GCG': 'A',
               'TAT': 'Y', 'TAC': 'Y', 'TAA': '*', 'TAG': '*',
               'CAT': 'H', 'CAC': 'H', 'CAA': 'Q', 'CAG': 'Q',
               'AAT': 'N', 'AAC': 'N', 'AAA': 'K', 'AAG': 'K',
               'GAT': 'D', 'GAC': 'D', 'GAA': 'E', 'GAG': 'E',
               'TGT': 'C', 'TGC': 'C', 'TGA': '*', 'TGG': 'W',
               'CGT': 'R', 'CGC': 'R', 'CGA': 'R', 'CGG': 'R',
               'AGT': 'S', 'AGC': 'S', 'AGA': 'R', 'AGG': 'R',
               'GGT': 'G', 'GGC': 'G', 'GGA': 'G', 'GGG': 'G'  }

def codon_table():

    return {   'TTT': 'F', 'TTC': 'F', 'TTA': 'L', 'TTG': 'L',
               'CTT': 'L', 'CTC': 'L', 'CTA': 'L', 'CTG': 'L',
               'ATT': 'I', 'ATC': 'I', 'ATA': 'I', 'ATG': 'M',
               'GTT': 'V', 'GTC': 'V', 'GTA': 'V', 'GTG': 'V',
               'TCT': 'S', 'TCC': 'S', 'TCA': 'S', 'TCG': 'S',
               'CCT': 'P', 'CCC': 'P', 'CCA': 'P', 'CCG': 'P',
               'ACT': 'T', 'ACC': 'T', 'ACA': 'T', 'ACG': 'T',
               'GCT': 'A', 'GCC': 'A', 'GCA': 'A', 'GCG': 'A',
               'TAT': 'Y', 'TAC': 'Y', 'TAA': '*', 'TAG': '*',
               'CAT': 'H', 'CAC': 'H', 'CAA': 'Q', 'CAG': 'Q',
               'AAT': 'N', 'AAC': 'N', 'AAA': 'K', 'AAG': 'K',
               'GAT': 'D', 'GAC': 'D', 'GAA': 'E', 'GAG': 'E',
               'TGT': 'C', 'TGC': 'C', 'TGA': '*', 'TGG': 'W',
               'CGT': 'R', 'CGC': 'R', 'CGA': 'R', 'CGG': 'R',
               'AGT': 'S', 'AGC': 'S', 'AGA': 'R', 'AGG': 'R',
               'GGT': 'G', 'GGC': 'G', 'GGA': 'G', 'GGG': 'G'  }

def get_strain_taxid_mapping():

    # "CENPK":           "TAX:889517",

    return { "S288C":           "TAX:559292",
             "FL100":           "TAX:947036",
             "RM11-1a":         "TAX:285006",
             "SK1":             "TAX:580239",
             "W303":            "TAX:580240",
             "Y55":             "TAX:580230",
             "Sigma1278b":      "TAX:658763",
             "AWRI1631":        "TAX:545124",
             "AWRI796":         "TAX:764097",
             "BY4741":          "TAX:1247190",
             "CBS7960":         "TAX:929587",
             "CLIB215":         "TAX:464025",
             "CLIB324":         "TAX:929629",
             "CLIB382":         "TAX:947035",
             "EC1118":          "TAX:643680",
             "EC9-8":           "TAX:1095001",
             "FostersB":        "TAX:764102",
             "FostersO":        "TAX:764101",
             "JAY291":          "TAX:574961",
             "Kyokai7":         "TAX:721032",
             "LalvinQA23":      "TAX:764098",
             "M22":             "TAX:538975",
             "PW5":             "TAX:947039",
             "RedStar":         "TAX:1337438",
             "T7":              "TAX:929585",
             "T73":             "TAX:471859",
             "UC5":             "TAX:947040",
             "VIN13":           "TAX:764099",
             "VL3":             "TAX:764100",
             "Y10":             "TAX:462210",
             "YJM269":          "TAX:929586",
             "YJM339":          "TAX:1337529",
             "YJM789":          "TAX:307796",
             "YPS163":          "TAX:538976",
             "ZTW1":            "TAX:1227742",
             "BY4742":          "NTR:100",
             "D273-10B":        "NTR:101",
             "DBVPG6044":       "NTR:102",
             "FY1679":          "NTR:103",
             "JK9-3d":          "NTR:104",
             "K11":             "NTR:105",
             "L1528":           "NTR:106",
             "SEY6210":         "NTR:107",
             "X2180-1A":        "NTR:108",
             "YPH499":          "NTR:109",
             "YPS128":          "NTR:110",
             "YS9":             "NTR:111",
             "Y55":             "NTR:112",
             "BC187":           "NTR:113",
             "UWOPSS":          "NTR:114",
             "CENPK":           "NTR:115",
             "CEN.PK":          "NTR:115",
             'Other':           "TAX:4932",
             'other':           "TAX:4932" }


def _get_child_ids(nex_session, parent_id, all_complex_goids):

    from src.models import GoRelation

    for x in nex_session.query(GoRelation).filter_by(parent_id=parent_id):
        if x.child.goid in all_complex_goids:
            continue
        all_complex_goids.add(x.child.goid)
        _get_child_ids(nex_session, x.child_id, all_complex_goids)

def read_complex_gpad_file(filename, nex_session, foundAnnotation, get_extension=None, get_support=None):

    from src.models import Referencedbentity, Complexdbentity, Go, Eco, Ro

    # 293865    GO:0032991      protein-containing complex
    all_complex_goids = set()
    go = nex_session.query(Go).filter_by(goid='GO:0032991').one_or_none()
    go_id = go.go_id
    all_complex_goids.add(go.goid)
    _get_child_ids(nex_session, go_id, all_complex_goids)

    # goid_to_go_id = dict([(x.goid, x.go_id) for x in nex_session.query(Go).all()])
    goid_to_go_id = _get_goid_to_go_id_mapping(nex_session)
    ecoid_to_eco_id = dict([(x.ecoid, x.eco_id) for x in nex_session.query(Eco).all()])
    roid_to_display_name = dict([(x.roid, x.display_name) for x in nex_session.query(Ro).all()])
    complexAcc_to_complex_id = dict([(x.complex_accession, x.dbentity_id) for x in nex_session.query(Complexdbentity).all()])

    all_complex_go_ids = set()
    for goid in all_complex_goids:
        if goid in goid_to_go_id:
            all_complex_go_ids.add(goid_to_go_id[goid])

    sgdid_to_reference_id = {}
    pmid_to_reference_id = {}
    for x in nex_session.query(Referencedbentity).all():
        pmid_to_reference_id[x.pmid] = x.dbentity_id
        sgdid_to_reference_id[x.sgdid] = x.dbentity_id
        
    f = None
    if filename.endswith('.gz'):
        f = gzip.open(filename, 'rt')
    else:
        f = open(filename)

    read_line = {}
    data = []

    bad_complex_annotations = set()
    for line in f:

        if line.startswith('!') or "NCBITaxon:559292" not in line:
            continue
        
        field = line.strip().split('\t')

        ## get rid of duplicate lines...
        if line in read_line:
            print ("Duplicate row: ", line)
            continue
        read_line[line] = 1

        ## complex accession
        complexAcc = field[0].replace("ComplexPortal:", '')
        complex_id = complexAcc_to_complex_id.get(complexAcc)
        if complex_id is None:
            print ("The complexAcc = ", complexAcc, " is not in COMPLEXDBENTITY table.")
            continue

        ## go_qualifier
        roid = field[2]
        go_qualifier = roid_to_display_name.get(roid)
        if go_qualifier is None:
            print ("The ROID = ", roid, " is not in RO table from 'read_complex_gpad_file' function.")
            continue

        ## go_id
        goid = field[3]
        go_id = goid_to_go_id.get(goid)
        if go_id is None:
            print("The GOID = ", goid, " is not in GO table.")
            continue
        if goid in all_complex_goids:
            bad_complex_annotations.add((complex_id, go_id))
            continue
            
        ## reference_id
        reference_id = None
        pmid = None
        if field[4].startswith('PMID:'):
            pmid = field[4][5:]    
            reference_id = pmid_to_reference_id.get(int(pmid))
            if reference_id is None:
                continue
        else:
            continue
    
        ## eco_id
        eco = field[5]
        eco_id = ecoid_to_eco_id.get(eco)
        if eco_id is None:
            print("The eco ID = ", eco, " is not in the ECO table.")
            continue

        ## date_created
        date_created = field[8]
        
        ## source
        source = field[9]

        annotation_type = 'manually curated'

        gosupport = field[6]
        goextension = ''
        if len(field) > 10:
            goextension = field[10]
        
        key = (complex_id, go_id, reference_id, go_qualifier, eco_id, gosupport, goextension)

        if key not in foundAnnotation:

            entry = { 'source': source,
                      'dbentity_id': complex_id,
                      'reference_id': reference_id,
                      'go_id': go_id,
                      'eco_id': eco_id,
	              'annotation_type': annotation_type,
                      'go_qualifier': go_qualifier,
                      'date_assigned': date_created,
                      'date_created': date_created,
                      'created_by': 'OTTO' }

            if get_extension == 1 and goextension:
                entry['goextension'] = goextension
            if get_support == 1 and gosupport:
                entry['gosupport'] = gosupport
            data.append(entry)

    return (data, bad_complex_annotations, all_complex_go_ids)


def add_NOT_to_go_qualifer(go_qualifier):

    not_mapping = {
        "acts upstream of, positive effect": "does NOT act upstream of, positive effect",
        "acts upstream of": "does NOT act upstream of",
        "colocalizes with": "does NOT colocalize with",
        "contributes to": "does NOT contribute to",
        "acts upstream of, negative effect": "does NOT act upstream of, negative effect",
        "enables": "does NOT enable",
        "acts upstream of or within": "does NOT act upstream of or within",
        "acts upstream of or within, positive effect": "does NOT act upstream of or within, positive effect",
        "acts upstream of or within, negative effect": "does NOT act upstream of or within, negative effect"
    }
    if go_qualifier in ["located in", "part of", "involved in"]:
        return "NOT " + go_qualifier
    if go_qualifier == "is active in":
        return "NOT active in"
    return not_mapping.get(go_qualifier)
    
def _get_goid_to_go_id_mapping_old(nex_session):

    from src.models import Go
    from sqlalchemy import text
    goid_to_go_id = dict(
        nex_session.execute(text("""
        SELECT goid, go_id
        FROM nex.go
        WHERE is_obsolete = '0'
        OR is_obsolete = 'f'
        OR is_obsolete = 'false'
        OR is_obsolete IS FALSE
        """)).fetchall()
    )

    return goid_to_go_id

def _get_goid_to_go_id_mapping(nex_session):
    from src.models import Go
    from sqlalchemy import text
    goid_to_go_id = dict(
        nex_session.execute(text(""" 
        SELECT goid, go_id
        FROM nex.go
        WHERE display_name not like 'obsolete %'
        """)).fetchall()
    )
    return goid_to_go_id

    
def read_noctua_gpad_file(filename, nex_session, sgdid_to_date_assigned, foundAnnotation, get_extension=None, get_support=None, new_pmids=None, dbentity_with_new_pmid=None, dbentity_id_with_annotation=None, bad_ref=None):

    from src.models import Referencedbentity, Pathwaydbentity, Dbentity, Go, Eco, Referencedeleted, Ro

    goid_to_go_id = _get_goid_to_go_id_mapping(nex_session)    
    format_name_to_eco_id = dict([(x.format_name, x.eco_id) for x in nex_session.query(Eco).all()])
    deleted_pmid_to_sgdid = dict([(x.pmid, x.sgdid) for x in nex_session.query(Referencedeleted).all()])
    roid_to_display_name = dict([(x.roid, x.display_name) for x in nex_session.query(Ro).all()])
    biocyc_id_to_dbentity_id = dict([(x.biocyc_id, x.dbentity_id) for x in nex_session.query(Pathwaydbentity).all()])

    pmid_to_reference_id = {}

    sgdid_to_reference_id = {}
    for x in nex_session.query(Referencedbentity).all():
        pmid_to_reference_id[x.pmid] = x.dbentity_id
        sgdid_to_reference_id[x.sgdid] = x.dbentity_id

    sgdid_to_dbentity_id = dict([(x.sgdid, x.dbentity_id) for x in nex_session.query(Dbentity).filter(or_(Dbentity.subclass == 'LOCUS', Dbentity.subclass == 'COMPLEX')).all()])

    f = None
    if filename.endswith('.gz'):
        f = gzip.open(filename, 'rt')
    else:
        f = open(filename)
        
    read_line = {}
    data = []

    for line in f:

        if line.startswith('!'):
            continue

        field = line.strip().split('\t')

        ## get rid of duplicate lines...
        if line in read_line:
            continue
        read_line[line] = 1

        ## SGDID
        sgdid = field[0].split(":")[1]
        dbentity_id = sgdid_to_dbentity_id.get(sgdid)
        if dbentity_id is None:
            print ("The sgdid = ", sgdid, " is not in DBENTITY table or is not for LOCUS/COMPLEX.")
            continue

        ## go_qualifier
        if not field[2]:
            print("No go qualifier is provided")
            continue
        is_a_NOT = False
        go_qualifier = None
        roid = None
        if 'NOT' in field[2]:
            is_a_NOT = True
            roid = field[2].replace('NOT|', '')
        else:
            roid = field[2]
        go_qualifier = roid_to_display_name.get(roid)
        if go_qualifier is None:
            print ("The ROID = ", field[2], " is not in RO table FROM 'read_noctua_gpad_file' function")
            continue
        go_qualifier = go_qualifier.replace("_", " ")
        if is_a_NOT:
            go_qualifier = add_NOT_to_go_qualifer(go_qualifier)
            if go_qualifier is None:
                print("go_qualifier=", go_qualifier, " is not in NOT mapping list")
                continue
        if go_qualifier not in allowed_go_qualifier_list:
            print("WARNING: new go_qualifier=", go_qualifier)
            continue
        
        ## go_id
        goid = field[3]
        go_id = goid_to_go_id.get(goid)
        if go_id is None:
            print("The GOID = ", goid, " is not in GO table.")
            continue
        
        ## eco_id
        eco = field[5]
        eco_id = format_name_to_eco_id.get(eco)
        if eco_id is None:
            print("The eco ID = ", eco, " is not in the ECO table.")
            continue
        
        ## source
        source = field[9]
        if source == 'MGI' or 'informatics.jax'in source:
            continue
        if 'yeastgenome' in source:
            source = 'SGD'
        elif 'uniprot' in source:
            source = 'UniProt'
        elif 'geneontology.org' in source:
            source = 'GOC'
        if source not in ['SGD', 'UniProt', 'GOC']:
            print("Unknown source: " + source)
            continue

        ## created_by
        annot_prop_dict = annot_prop_to_dict(field[11])
        orcid = annot_prop_dict.get('contributor').replace('http://orcid.org/', '')
        created_by = curator_id.get(orcid)
                
        ## reference_id
        reference_id = None
        annotation_type = 'manually curated'
        pmid = None
        if field[4].startswith('PMID:'):
            pmid = field[4][5:]    # PMID:1234567; need to be 1234567
            if int(pmid) in deleted_pmid_to_sgdid:
                continue
            reference_id = pmid_to_reference_id.get(int(pmid))
        elif field[4].startswith('SGD_PWY:'):
            biocyc_id = field[4][8:]
            reference_id = biocyc_id_to_dbentity_id.get(biocyc_id)
            annotation_type = 'computational'
        else:
            ref_sgdid = go_ref_mapping.get(field[4])
            if ref_sgdid is None:
                if bad_ref is not None and field[4] not in bad_ref:
                    bad_ref.append(field[4])
                continue
            reference_id = sgdid_to_reference_id.get(ref_sgdid)
        if reference_id is None:
            if pmid is None:
                print("NO REFERENCE: line=", line)
                continue
            print("The PMID = " + str(pmid) + " is not in the REFERENCEDBENTITY table.")
            if new_pmids is not None:
                if pmid not in new_pmids:
                    new_pmids.append(pmid)
            continue

        ## date_created
        # date_created = str(field[8][0:4]) + '-' + str(field[8][4:6]) + '-' + str(field[8][6:])
        date_created = field[8]
        date_assigned = sgdid_to_date_assigned.get(sgdid)
        if date_assigned is None:
            date_assigned = date_created
        # annotation_type = 'manually curated'

        key = (dbentity_id, go_id, reference_id, go_qualifier, eco_id, field[6], field[10])

        dbentity_id_with_annotation[dbentity_id] = 1
        
        if key not in foundAnnotation:
                 
            entry = { 'source': source,
                      'dbentity_id': dbentity_id,
                      'reference_id': reference_id,
                      'go_id': go_id,
                      'eco_id': eco_id,
                      'annotation_type': annotation_type,
                      'go_qualifier': go_qualifier,
                      'date_assigned': date_assigned,
                      'date_created': date_created,
                      'created_by': created_by }

            if get_extension == 1 and field[10] != '':
                entry['goextension'] = field[10]
            if get_support == 1 and field[6] != '':
                entry['gosupport'] = field[6]
            data.append(entry)
            
            foundAnnotation[key] = 1
        
    return data


def read_gpad_file(filename, nex_session, uniprot_to_date_assigned, uniprot_to_sgdid_list, foundAnnotation, get_extension=None, get_support=None, dbentity_with_uniprot=None, bad_ref=None):

    from src.models import Referencedbentity, Locusdbentity, Go, EcoAlias, Ro
    # import src.scripts.loading.config

    # goid_to_go_id = dict([(x.goid, x.go_id) for x in nex_session.query(Go).all()])
    goid_to_go_id = _get_goid_to_go_id_mapping(nex_session)
    evidence_to_eco_id = dict([(x.display_name, x.eco_id) for x in nex_session.query(EcoAlias).all()])
    roid_to_display_name = dict([(x.roid, x.display_name) for x in nex_session.query(Ro).all()])
    
    pmid_to_reference_id = {}
    sgdid_to_reference_id = {}
    for x in nex_session.query(Referencedbentity).all():
        pmid_to_reference_id[x.pmid] = x.dbentity_id
        sgdid_to_reference_id[x.sgdid] = x.dbentity_id

    sgdid_to_locus_id = dict([(x.sgdid, x.dbentity_id) for x in nex_session.query(Locusdbentity).all()])

    f = None
    if filename.endswith('.gz'):
        f = gzip.open(filename, 'rt')
    else:
        f = open(filename)
    
    read_line = {}
    data = []

    for line in f:

        if line.startswith('!'):
            continue

        field = line.strip().split('\t')
        if field[9] != 'SGD' and field[9] != 'GO_Central' and not field[11].startswith('go_evidence=IEA'):
            continue

        ## get rid of duplicate lines...                                                                    
        if line in read_line:
            continue
        read_line[line] = 1

        ## uniprot ID & SGDIDs                                                                              
        uniprotID = field[1]
        
        ## go_qualifier
        if field[2] is None:
            print("No go qualifier is provided")
            continue
        is_a_NOT = False
        go_qualifier = None
        roid = None
        if 'NOT' in field[2]:
            is_a_NOT = True
            roid = field[2].replace('NOT|', '')
        else:
            roid = field[2]
        if ":" in roid:
            go_qualifier = roid_to_display_name.get(roid)
            if go_qualifier is None:
                go_qualifier = roid.replace("_", " ")
        else:
            go_qualifier = roid.replace("_", " ")
        if is_a_NOT:
            go_qualifier = add_NOT_to_go_qualifer(go_qualifier)
            if go_qualifier is None:
                print("go_qualifier=", go_qualifier, " is not in NOT mapping list")
                continue
        if go_qualifier not in allowed_go_qualifier_list:
            print("WARNING: new go_qualifier=", go_qualifier)
            continue
        
        ## go_id                                                                                            
        goid = field[3]
        go_id = goid_to_go_id.get(goid)
        if go_id is None:
            print("The GOID = ", goid, " is not in GO table.")
            continue

        ## eco_id                                                                                           
        # go_evidence=IMP|id=2113463881|curator_name=Kimberly Van Auken                                     
        annot_prop_dict = annot_prop_to_dict(field[11])
        go_evidence = annot_prop_dict.get('go_evidence')
        eco_id = evidence_to_eco_id.get(go_evidence)
        if eco_id is None:
            print("The go_evidence = ", annotation.go_evidence, " is not in the ECO table.")
            continue

        ## source                                                                                           
        source = field[9]

        ## created_by                                                                                       
        if (source != 'SGD' and go_evidence == 'IEA') or source == 'GO_Central':
            created_by = computational_created_by
        else:
            curator_name = annot_prop_dict.get('curator_name')
            curator_name = curator_name.replace(" [Expired account]", "") 
            created_by = curator_id.get(curator_name)

        ## dbentity_id list
        dbentity_ids = []
        sgdid_list = uniprot_to_sgdid_list.get(uniprotID)
        if sgdid_list is None:
            # print "UniProt ID ", uniprotID, " is not in GPI file."
            continue

        for sgdid in sgdid_list:
            if sgdid == '':
                continue
            locus_id = sgdid_to_locus_id.get(sgdid)
            if locus_id is None:
                # print "The sgdid = ", sgdid, " is not in LOCUSDBENTITY table."
                continue    
            dbentity_ids.append(locus_id)
            if dbentity_with_uniprot is not None:
                dbentity_with_uniprot[locus_id] = 1

        ## reference_id                                                                                     
        reference_id = None
        pmid = None
        if field[4].startswith('PMID:'):
            pmid = field[4][5:]    # PMID:1234567; need to be 1234567                                       
            reference_id = pmid_to_reference_id.get(int(pmid))
        else:
            ref_sgdid = go_ref_mapping.get(field[4])
            if ref_sgdid is None:
                if bad_ref is not None and field[4] not in bad_ref:
                    bad_ref.append(field[4])
                # print "UNKNOWN REF: ", field[4], ", line=", line
                continue
            reference_id = sgdid_to_reference_id.get(ref_sgdid)
        if reference_id is None:
            continue
        
        # assigned_group = field[9]           
        # eg, SGD for manual cuartion + HTP;
        # Interpro, UniPathway, UniProtKB, GOC, RefGenome for computational annotation
        # taxon_id = field[7]                  

        if "_" in str(field[8]):
            date_created = field[8]
        else:
            date_created = str(field[8][0:4]) + '-' + str(field[8][4:6]) + '-' + str(field[8][6:])
        
        if source == 'SGD':
            # date_assigned = uniprot_to_date_assigned.get(uniprotID)
            if go_evidence.startswith('H'):
                annotation_type = 'high-throughput'
            else:
                annotation_type = 'manually curated'
        else:
            if go_evidence.startswith('H'):
                annotation_type = 'high-throughput'
            elif go_evidence in ['IEA', 'IBA'] :
                annotation_type = 'computational'
            else:
                annotation_type = 'manually curated'

        date_assigned = date_created
        
        for locus_id in dbentity_ids: 
            entry = { 'source': source,
                      'dbentity_id': locus_id,
                      'reference_id': reference_id,
                      'go_id': go_id,
                      'eco_id': eco_id,
                      'annotation_type': annotation_type,
                      'go_qualifier': go_qualifier,
                      'date_assigned': date_assigned,
                      'date_created': date_created,
                      'created_by': created_by } 
                        
            if get_extension == 1 and field[10] != '':
                entry['goextension'] = field[10]
            if get_support == 1 and field[6] != '':
                entry['gosupport'] = field[6]

            data.append(entry)
   
            key = (locus_id, go_id, reference_id, go_qualifier, eco_id, field[6], field[10])
            foundAnnotation[key] = 1

    return data

def annot_prop_to_dict(annot_prop):

    annot_prop_dict = {}
    for annot_prop in annot_prop.split('|'):
        annot = annot_prop.split('=')
        annot_prop_dict[annot[0]] = annot[1]
    return annot_prop_dict
        
def read_gpi_file(filename):

    f = None
    if filename.endswith('.gz'):
        f = gzip.open(filename, 'rt')
    else:
        f = open(filename)

    uniprot_to_date_assigned = {}
    uniprot_to_sgdid_list = {}

    for line in f:

        if line.startswith('!'):
            continue

        field = line.strip().split('\t')

        if len(field) < 10:
            continue

        # same uniprot ID for multiple RNA entries                                                  
        
        # uniprotID = field[0].split(":")[1]
        uniprotID = field[1]
        sgdidlist = field[8].replace('SGD:', '')
        sgdid_list = [] if uniprot_to_sgdid_list.get(uniprotID) is None else uniprot_to_sgdid_list.get(uniprotID)
        for sgdid in sgdidlist.split('|'):
            if sgdid not in sgdid_list:
                sgdid_list.append(sgdid)
        uniprot_to_sgdid_list[uniprotID] = sgdid_list

        for pair in field[9].split('|'):
            if not pair.startswith('go_annotation_complete'):
                continue
            property = pair.split('=')
            date = property[1]
            uniprot_to_date_assigned[uniprotID] = str(date[0:4]) + '-' + str(date[4:6]) + '-' + str(date[6:])

    f.close()

    return [uniprot_to_date_assigned, uniprot_to_sgdid_list]

def parse_gpad2_annotation_properties(annot_prop):
    """Parse a GPAD 2.0 Annotation-Properties column (column 12) into a dict of lists.

    The column is a '|'-separated list of key=value pairs, e.g.:
      id=GOA:5063228164|comment=go_evidence:IDA|noctua-model-id=gomodel:SGD_S000000001|model-state=production|contributor-id=https://orcid.org/AAAA|https://orcid.org/BBBB

    A single key can carry several '|'-separated values (contributor-id in
    particular, when an annotation has more than one contributor), so every key
    maps to a list of values. Bare segments that contain no '=' (the trailing
    ORCIDs of a multi-contributor annotation) are appended to the most recently
    seen key.

    NOTE: annot_prop_to_dict() cannot be reused here - it splits every segment on
    '=' and would raise IndexError on those bare ORCID continuations.
    """
    props = {}
    last_key = None
    for segment in annot_prop.split('|'):
        if '=' in segment:
            key, value = segment.split('=', 1)
            props.setdefault(key, []).append(value)
            last_key = key
        elif last_key is not None and segment != '':
            props[last_key].append(segment)
    return props

def read_gpad2_file(filename, nex_session, sgdid_to_date_assigned, foundAnnotation,
                    get_extension=None, get_support=None, new_pmids=None,
                    dbentity_with_new_pmid=None, dbentity_id_with_annotation=None,
                    bad_ref=None):
    """Parser for the by-taxon GPAD 2.0 file from the QuickGO/EBI pipeline:
        http://current.geneontology.org/annotations/gpad/YEAST-mod.gpad.gz

    This replaces the two inputs read_gpad_file() + read_noctua_gpad_file() use
    today. Differences from read_gpad_file() (which parses the EBI
    gp_association.559292_sgd file, GPAD 1.x, keyed on UniProtKB accessions):

      * DB_Object_ID (col 1) is already an SGDID, so no UniProt->SGDID mapping
        (and therefore no GPI lookup) is needed to resolve the gene product.
      * Column layout is GPAD 2.0: negation is its own column (col 2) and the
        relation (col 3) is an RO/BFO id rather than a qualifier label.
      * The GO evidence code is not a first-class column; it is embedded in the
        annotation-properties column as 'comment=go_evidence:XXX'.
      * The file folds in the GO-CAM/noctua annotations (noctua-model-id,
        contributor-id ORCIDs, model-state). read_noctua_gpad_file() must NOT be
        run in addition to this, or those annotations get loaded twice.

    Complex (COMPLEX-subclass) annotations are still handled by the dedicated
    read_complex_gpad_file() path; entries here dedupe against those via
    foundAnnotation, exactly as the noctua data does today.
    """
    from src.models import Referencedbentity, Pathwaydbentity, Dbentity, Go, EcoAlias, Ro, Referencedeleted

    goid_to_go_id = _get_goid_to_go_id_mapping(nex_session)
    evidence_to_eco_id = dict([(x.display_name, x.eco_id) for x in nex_session.query(EcoAlias).all()])
    roid_to_display_name = dict([(x.roid, x.display_name) for x in nex_session.query(Ro).all()])
    deleted_pmid_to_sgdid = dict([(x.pmid, x.sgdid) for x in nex_session.query(Referencedeleted).all()])
    biocyc_id_to_dbentity_id = dict([(x.biocyc_id, x.dbentity_id) for x in nex_session.query(Pathwaydbentity).all()])

    pmid_to_reference_id = {}
    sgdid_to_reference_id = {}
    for x in nex_session.query(Referencedbentity).all():
        pmid_to_reference_id[x.pmid] = x.dbentity_id
        sgdid_to_reference_id[x.sgdid] = x.dbentity_id

    sgdid_to_dbentity_id = dict([(x.sgdid, x.dbentity_id) for x in nex_session.query(Dbentity).filter(or_(Dbentity.subclass == 'LOCUS', Dbentity.subclass == 'COMPLEX')).all()])
    ## ComplexPortal annotations are only meaningful on complexes (they describe
    ## the complex itself, not its member ORFs/RNAs). Keep the set of COMPLEX
    ## dbentity_ids so ComplexPortal-sourced rows on a LOCUS gene product can be
    ## suppressed below.
    complex_dbentity_ids = set(x.dbentity_id for x in nex_session.query(Dbentity).filter(Dbentity.subclass == 'COMPLEX').all())

    f = gzip.open(filename, 'rt') if filename.endswith('.gz') else open(filename)

    read_line = {}
    data = []

    for line in f:

        if line.startswith('!'):
            continue

        field = line.strip().split('\t')
        if len(field) < 12:
            continue

        ## get rid of duplicate lines...
        if line in read_line:
            continue
        read_line[line] = 1

        ## DB_Object_ID (col 1) -> SGDID
        if not field[0].startswith('SGD:'):
            continue
        sgdid = field[0].split(':')[1]
        dbentity_id = sgdid_to_dbentity_id.get(sgdid)
        if dbentity_id is None:
            # print("The sgdid = ", sgdid, " is not in DBENTITY table or is not LOCUS/COMPLEX.")
            continue

        ## negation (col 2) + relation (col 3) -> go_qualifier
        is_a_NOT = field[1].strip() == 'NOT'
        roid = field[2]
        if not roid:
            print("No relation (go qualifier) is provided")
            continue
        go_qualifier = roid_to_display_name.get(roid)
        if go_qualifier is None:
            print("The ROID = ", roid, " is not in RO table (read_gpad2_file).")
            continue
        go_qualifier = go_qualifier.replace("_", " ")
        if is_a_NOT:
            go_qualifier = add_NOT_to_go_qualifer(go_qualifier)
            if go_qualifier is None:
                print("go_qualifier for roid=", roid, " is not in NOT mapping list")
                continue
        if go_qualifier not in allowed_go_qualifier_list:
            print("WARNING: new go_qualifier=", go_qualifier)
            continue

        ## GO ID (col 4)
        goid = field[3]
        go_id = goid_to_go_id.get(goid)
        if go_id is None:
            print("The GOID = ", goid, " is not in GO table.")
            continue

        ## annotation properties (col 12)
        props = parse_gpad2_annotation_properties(field[11])

        ## eco_id - the GO evidence code lives in 'comment=go_evidence:XXX'.
        ## We map the 3-letter evidence code -> eco_id (via EcoAlias) rather than
        ## using the ECO column (col 6) directly, so the stored eco_id stays
        ## identical to what read_gpad_file() loads today.
        go_evidence = None
        for comment in props.get('comment', []):
            if comment.startswith('go_evidence:'):
                go_evidence = comment.split(':', 1)[1]
                break
        if go_evidence is None:
            print("No go_evidence found in properties: ", field[11])
            continue
        eco_id = evidence_to_eco_id.get(go_evidence)
        if eco_id is None:
            print("The go_evidence = ", go_evidence, " is not in the ECO table.")
            continue

        ## source (col 10 = Assigned_by)
        source = field[9]
        if 'yeastgenome' in source:
            source = 'SGD'
        elif source == 'UniProtKB':
            source = 'UniProt'

        ## Only load ComplexPortal annotations for complexes; suppress any
        ## ComplexPortal-sourced annotation whose gene product is an ORF/RNA
        ## (LOCUS). Complex annotations come from the dedicated complex portal
        ## GPAD file (read_complex_gpad_file), so nothing valid is lost here.
        if source == 'ComplexPortal' and dbentity_id not in complex_dbentity_ids:
            continue

        ## Drop ComplexPortal NAS annotations. The by-taxon GPAD maps the NAS
        ## evidence code to the generic ECO:0000303, but read_complex_gpad_file
        ## loads the same assertions from complex_portal.v2.gpad with the
        ## ComplexPortal-native ECO:0005547 ('biological system reconstruction
        ## evidence ...'), so the NAS-coded rows here are just duplicates.
        if source == 'ComplexPortal' and go_evidence == 'NAS':
            continue

        ## created_by
        if (source != 'SGD' and go_evidence == 'IEA') or source == 'GO_Central':
            created_by = computational_created_by
        else:
            ## manual annotation: map the first known contributor ORCID to a curator.
            ## Falls back to computational_created_by when the ORCID is unknown
            ## (created_by is NOT NULL); flag for review if a curator is missing.
            created_by = computational_created_by
            for orcid in props.get('contributor-id', []):
                code = curator_id.get(orcid.replace('https://orcid.org/', '').replace('http://orcid.org/', ''))
                if code is not None:
                    created_by = code
                    break

        ## reference_id (col 5)
        reference_id = None
        pmid = None
        annotation_type_override = None
        if field[4].startswith('PMID:'):
            pmid = field[4][5:]
            if int(pmid) in deleted_pmid_to_sgdid:
                continue
            reference_id = pmid_to_reference_id.get(int(pmid))
        elif field[4].startswith('SGD_PWY:'):
            biocyc_id = field[4][8:]
            reference_id = biocyc_id_to_dbentity_id.get(biocyc_id)
            annotation_type_override = 'computational'
        else:
            ref_sgdid = go_ref_mapping.get(field[4])
            if ref_sgdid is None:
                if bad_ref is not None and field[4] not in bad_ref:
                    bad_ref.append(field[4])
                continue
            reference_id = sgdid_to_reference_id.get(ref_sgdid)
        if reference_id is None:
            if pmid is not None:
                print("The PMID = " + str(pmid) + " is not in the REFERENCEDBENTITY table.")
                if new_pmids is not None and pmid not in new_pmids:
                    new_pmids.append(pmid)
                if dbentity_with_new_pmid is not None:
                    dbentity_with_new_pmid[dbentity_id] = 1
            continue

        ## date_created (col 9) - GPAD 2.0 dates are 'YYYY-MM-DD'; be defensive
        raw_date = field[8]
        if '-' in raw_date:
            date_created = raw_date
        elif len(raw_date) >= 8 and raw_date[:8].isdigit():
            date_created = raw_date[0:4] + '-' + raw_date[4:6] + '-' + raw_date[6:8]
        else:
            date_created = raw_date

        ## annotation_type
        if annotation_type_override is not None:
            annotation_type = annotation_type_override
        elif go_evidence.startswith('H'):
            annotation_type = 'high-throughput'
        elif source != 'SGD' and go_evidence in ['IEA', 'IBA']:
            annotation_type = 'computational'
        else:
            annotation_type = 'manually curated'

        ## SGD's GPI no longer carries go-annotation-complete, so most genes have no
        ## GPI date: new annotations then take the GPAD date, and the loader keeps
        ## the date_assigned already in the database for existing ones
        date_assigned = sgdid_to_date_assigned.get(sgdid)
        date_assigned_from_gpi = bool(date_assigned)
        if not date_assigned:
            date_assigned = date_created

        key = (dbentity_id, go_id, reference_id, go_qualifier, eco_id, field[6], field[10])
        if dbentity_id_with_annotation is not None:
            dbentity_id_with_annotation[dbentity_id] = 1

        if key not in foundAnnotation:
            entry = { 'source': source,
                      'dbentity_id': dbentity_id,
                      'reference_id': reference_id,
                      'go_id': go_id,
                      'eco_id': eco_id,
                      'annotation_type': annotation_type,
                      'go_qualifier': go_qualifier,
                      'date_assigned': date_assigned,
                      'date_assigned_from_gpi': date_assigned_from_gpi,
                      'date_created': date_created,
                      'created_by': created_by }
            if get_extension == 1 and field[10] != '':
                entry['goextension'] = field[10]
            if get_support == 1 and field[6] != '':
                entry['gosupport'] = field[6]
            data.append(entry)
            foundAnnotation[key] = 1

    f.close()
    return data

def read_gpi2_file(filename):
    """Parser for the by-taxon GPI 2.0 file from the QuickGO/EBI pipeline:
        http://current.geneontology.org/annotations/gpi/YEAST-mod.gpi.gz

    This file is keyed on SGDIDs (col 1), so - unlike read_gpi_file(), which
    builds a UniProt->SGDID map from the EBI gp_information.559292_sgd file -
    it returns sgdid_to_date_assigned directly, taken from the
    'go-annotation-complete' gene-product property (col 11). Files generated
    before GPI property names switched to dashes spell it
    'go_annotation_complete', so both are accepted.
    """
    f = gzip.open(filename, 'rt') if filename.endswith('.gz') else open(filename)

    sgdid_to_date_assigned = {}

    for line in f:

        if line.startswith('!'):
            continue

        field = line.strip().split('\t')
        if len(field) < 11:
            continue
        if not field[0].startswith('SGD:'):
            continue

        sgdid = field[0].split(':')[1]
        for pair in field[10].split('|'):
            if pair.startswith(('go-annotation-complete=', 'go_annotation_complete=')):
                date = pair.split('=', 1)[1]
                if date == '':
                    ## some rows carry an empty go-annotation-complete= ; do not
                    ## store it, so the caller falls back to date_created
                    break
                if len(date) >= 8 and date[:8].isdigit():
                    sgdid_to_date_assigned[sgdid] = date[0:4] + '-' + date[4:6] + '-' + date[6:8]
                else:
                    sgdid_to_date_assigned[sgdid] = date
                break

    f.close()
    return sgdid_to_date_assigned

def get_go_extension_link(dbxref_id):

    if dbxref_id.startswith('SGD:S'):
        sgdid = dbxref_id.replace('SGD:', '')
        return "/locus/" + sgdid + "/overview"
    if dbxref_id.startswith('GO:'):
        return "http://amigo.geneontology.org/amigo/term/" + dbxref_id
    if dbxref_id.startswith('UniProtKB:'):
        uniprotID = dbxref_id.replace('UniProtKB:', '')
        return "http://www.uniprot.org/uniprot/" + uniprotID
    if dbxref_id.startswith('CHEBI:'):
        return "http://www.ebi.ac.uk/chebi/searchId.do?chebiId=" + dbxref_id
    if dbxref_id.startswith('SO:'):
        return "http://www.sequenceontology.org/browser/current_svn/term/" + dbxref_id
    if dbxref_id.startswith('SGD_PWY:'):
        dbxref_id = dbxref_id.replace("SGD_PWY:", "")
        return "https://pathway.yeastgenome.org/YEAST/new-image?type=PATHWAY&object=" + dbxref_id + "&detail-level=2"
    if dbxref_id.startswith('RNAcentral:'):
        id = dbxref_id.replace('RNAcentral:', '')
        return "http://rnacentral.org/rna/" + id
    if dbxref_id.startswith('UniProtKB-KW:'):
        id = dbxref_id.replace('UniProtKB-KW:', '')
        return "http://www.uniprot.org/keywords/" + id
    if dbxref_id.startswith('UniProtKB-SubCell:'):
        id = dbxref_id.replace('UniProtKB-SubCell:', '')
        return "http://www.uniprot.org/locations/" + id
    if dbxref_id.startswith('InterPro:'):
        id = dbxref_id.replace('InterPro:', '')
        return "http://www.ebi.ac.uk/interpro/entry/" + id
    if dbxref_id.startswith('EC:'):
        EC = dbxref_id.replace('EC:', '')
        return "http://enzyme.expasy.org/EC/" + EC
    # if dbxref_id.startswith('UniPathway:'):
    #    id = dbxref_id.replace('UniPathway:', '')
    #    return "http://www.grenoble.prabi.fr/obiwarehouse/unipathway/upa?upid=" + id
    if dbxref_id.startswith('HAMAP:'):
        id = dbxref_id.replace('HAMAP:', '')
        return "http://hamap.expasy.org/unirule/" + id
    if dbxref_id.startswith('protein_id:'):
        id = dbxref_id.replace('protein_id:', '')
        return "http://www.ncbi.nlm.nih.gov/protein/" + id
    if dbxref_id.startswith('EMBL:'):
        id = dbxref_id.replace('EMBL:', '')
        return "http://www.ebi.ac.uk/Tools/dbfetch/emblfetch?style=html&id=" + id
    if dbxref_id.startswith('MGI:'):
        id = dbxref_id.replace('MGI:MGI:', 'MGI:')
        return "http://www.informatics.jax.org/marker/" + id
    if dbxref_id.startswith('PANTHER:'):
        id = dbxref_id.replace('PANTHER:', '')
        return "http://pantree.org/node/annotationNode.jsp?id=" + id
    if dbxref_id.startswith('araport11:'):
        id = dbxref_id.replace('araport11:', '')
        return "https://www.araport.org/search/thalemine/" + id
    if dbxref_id.startswith('ComplexPortal:'):
        id = dbxref_id.replace('ComplexPortal:', '')
        return "https://www.ebi.ac.uk/complexportal/complex/" + id
    if dbxref_id.startswith('TAIR:'):
        id = dbxref_id.replace('TAIR:', '')
        return "https://www.arabidopsis.org/servlets/TairObject?accession=" + id
    if dbxref_id.startswith('PomBase:'):
        id = dbxref_id.replace('PomBase:', '')
        return "https://www.pombase.org/gene/" + id
    if dbxref_id.startswith('RGD:'):
        id = dbxref_id.replace('RGD:', '')
        return "https://rgd.mcw.edu/rgdweb/report/gene/main.html?id=" + id
    if dbxref_id.startswith('CGD:'):
        id = dbxref_id.replace('CGD:', '')
        return "http://www.candidagenome.org/cgi-bin/GO/goAnnotation.pl?dbid=" + id
    if dbxref_id.startswith('dictyBase:'):
        id = dbxref_id.replace('dictyBase:', '')
        return "http://dictybase.org/gene/" + id
    if dbxref_id.startswith('ZFIN:'):
        id = dbxref_id.replace('ZFIN:', '')
        return "https://zfin.org/" + id
    if dbxref_id.startswith('FB:'):
        id = dbxref_id.replace('FB:', '')
        return "http://flybase.org/reports/" + id
    if dbxref_id.startswith('WB:'):
        id = dbxref_id.replace('WB:', '')
        return "https://wormbase.org/species/c_elegans/gene/" + id
    if dbxref_id.startswith('UniRule:'):
        id = dbxref_id.replace('UniRule:', '')
        return "https://www.uniprot.org/unirule/" + id
    if dbxref_id.startswith('Rfam:'):
        id = dbxref_id.replace('Rfam:', '')
        return "http://rfam.xfam.org/family/" + id
    if dbxref_id.startswith('ComplexPortal:'):
        id = dbxref_id.replace('ComplexPortal:', '')
        return "https://www.ebi.ac.uk/complexportal/complex/" + id
    return "Unknown"

def children_from_obo(filename, ancestor):
    f = open(filename, 'r')
    child = ''
    parent_to_children = {}
    id_to_rank = {}
    for line in f:
        line = line.strip()
        pieces = line.split(': ')
        if pieces[0] == 'id':
            child = pieces[1]
        if pieces[0] == 'is_a':
            parent = pieces[1].split(' ')[0]
            if parent not in parent_to_children:
                parent_to_children[parent] = []
            parent_to_children[parent].append(child)
        if pieces[0] == 'property_value' and pieces[1].startswith('has_rank NCBITaxon:'):
            id_to_rank[child] = pieces[1].replace("has_rank NCBITaxon:", "") 
            # id_to_rank[child] = pieces[1].replace("has_rank ", "")   

    # do breadth first search of parent_to_children
    # populate filtered_parent_set
    filtered_parent_set = []
    working_set = []
    working_set.append(ancestor)
    filtered_id_to_rank = {}
    while len(working_set) > 0:
        current = working_set[0]
        working_set = working_set[1:]
        filtered_parent_set.append(current)
        filtered_id_to_rank[current] = id_to_rank.get(current)
        if current in parent_to_children:
            for child in parent_to_children[current]:
                if child not in filtered_parent_set:
                    working_set.append(child)
        
    return [filtered_parent_set, filtered_id_to_rank]


def read_obo(ontology, filename, key_switch, parent_to_children, is_obsolete_id, source, alias_source=None):
    terms = []
    f = open(filename, 'r')    
    term = None
    id_name = key_switch.get('id')
    if id_name is None:
        id_name = key_switch.get('xref')
    is_obsolete_ecoid = {}
    id_to_id = {}
    parent_child_pair = {}
    found_alias = {}
    for line in f:
        line = line.strip()
        ## remove all back slashes
        line = line.replace("\\", "")
        if ontology != 'RO' and line == '[Typedef]':
            break
        if ontology == 'OBI' and (line.startswith('property_value:') or line.startswith('owl-')):
            continue
        if line == '[Term]' or line == '[Typedef]':
            if term is not None:
                terms.append(term)
            if alias_source is None:
                term = { 'source': { 'display_name': source } }
            else:
                term = { 'aliases': [],
                         'urls': [],
                         'source': { 'display_name': source } }

        elif term is not None:
            pieces = line.split(': ')
            if ontology == 'RO' and pieces[0] == 'id':
                id = pieces[1]
            if len(pieces) >= 2:
                if alias_source and pieces[0] == 'synonym':
                    if len(pieces) > 2:
                        pieces.pop(0)
                        synonym_line = ": ".join(pieces)
                    else:
                        synonym_line = pieces[1]
                    quotation_split = synonym_line.split('"')
                    alias_name = quotation_split[1]
                    type = quotation_split[2].split('[')[0].strip()
                    alias_type = type.split(' ')[0]
                    if ontology == 'CHEBI':
                        alias_type = type[:40]
                        if alias_type not in ('EXACT', 'RELATED', 'EXACT IUPAC_NAME'):
                            continue
                        if alias_type == 'EXACT IUPAC_NAME':
                            alias_type = 'IUPAC name'
                        if len(alias_name) >= 500 or (alias_name, alias_type) in [(x['display_name'], x['alias_type']) for x in term['aliases']]:
                            continue            
                    if ontology == 'DO' and alias_type not in ('EXACT', 'RELATED'):
                        continue
                    if (term[id_name], alias_name, alias_type) in found_alias:
                        continue
                    term['aliases'].append({'display_name': alias_name, "alias_type": alias_type, "source": {"display_name": alias_source}})
                    found_alias[(term[id_name], alias_name, alias_type)] = 1
                elif ontology == 'GO' and (pieces[0] == 'is_a' or pieces[0] == 'relationship'):
                    if term.get('display_name') is None:
                        continue
                    # is_a: GO:0051231 ! spindle elongation
                    # relationship: part_of GO:0015767 ! lactose transport
                    parent = pieces[1].split('!')[0].strip()
                    relation_type = 'is a'
                    if pieces[0] == 'relationship':
                        type_goid = parent.split(' ')
                        relation_type = type_goid[0].replace('_', ' ')
                        parent = type_goid[1].strip()
                    if (parent, term['goid']) in parent_child_pair:
                        continue
                    parent_child_pair[(parent, term['goid'])] = 1
                    ro_id = get_relation_to_ro_id(relation_type)
                    if ro_id is None:
                        print(relation_type, " is not in RO table from 'read_obo' function.")
                        continue
                    if parent not in parent_to_children:
                        parent_to_children[parent] = []
                    parent_to_children[parent].append({id_name: term[id_name], 'display_name': term['display_name'], key_switch['namespace']: term[key_switch['namespace']],'source': {'display_name': source}, 'ro_id': ro_id})
                elif pieces[0] == 'is_a' and term.get('display_name') and term.get(id_name):
                    parent = pieces[1].split('!')[0].strip()
                    if parent not in parent_to_children:
                        parent_to_children[parent] = []
                    if id_name == 'roid':
                        parent_to_children[parent].append({id_name: term[id_name], 'display_name': term['display_name'], 'source': {'display_name': source}, 'relation_type': 'is a'})
                    elif key_switch.get('namespace'):
                        parent_to_children[parent].append({id_name: term[id_name], 'display_name': term['display_name'], key_switch['namespace']: term[key_switch['namespace']], 'source': {'display_name': source}, 'ro_id': get_relation_to_ro_id('is a')})
                    else:
                        parent_to_children[parent].append({id_name: term[id_name], 'display_name': term['display_name'], 'source': {'display_name': source}, 'ro_id': get_relation_to_ro_id('is a')})
                elif pieces[0] in key_switch:
                    text = pieces[1]
                    key = pieces[0]
                    if ontology == 'RO':
                        if pieces[0] == 'xref':
                            id_to_id[pieces[1]] = id
                            id = ''
                        elif pieces[0] == 'name':
                            text = text.replace("_", " ")
                    if ontology == 'GO' and pieces[0] == 'namespace':
                        text = text.replace("_", " ")
                    if pieces[0] == 'def':
                        defline = pieces[1]
                        if len(pieces) > 2:
                            pieces.pop(0)
                            defline = ": ".join(pieces) 
                        quotation_split = defline.split('" [')
                        text = quotation_split[0][1:]
                        text = text.replace("\\", "")
                    term[key_switch[key]] = text
                elif pieces[0] == 'is_obsolete':
                    is_obsolete_id[term[id_name]] = 1

    if term is not None:
        terms.append(term)

    f.close()
    if ontology == 'RO':
        return [terms, id_to_id]
    else:
        return terms


def clean_up_orphans(nex_session_maker, child_cls, parent_cls, class_type):
    nex_session = nex_session_maker()
    child_table_ids = nex_session.query(child_cls.id).subquery()
    query = nex_session.query(parent_cls).filter_by(class_type=class_type).filter(not_(parent_cls.id.in_(child_table_ids)))
    deleted_count = query.count()
    query.delete(synchronize_session=False)
    nex_session.commit()
    nex_session.close()
    return deleted_count

word_to_dbentity_id = None

number_to_roman = {'01': 'I', '1': 'I',
                   '02': 'II', '2': 'II',
                   '03': 'III', '3': 'III',
                   '04': 'IV', '4': 'IV',
                   '05': 'V', '5': 'V',
                   '06': 'VI', '6': 'VI',
                   '07': 'VII', '7': 'VII',
                   '08': 'VIII', '8': 'VIII',
                   '09': 'IX', '9': 'IX',
                   '10': 'X',
                   '11': 'XI',
                   '12': 'XII',
                   '13': 'XIII',
                   '14': 'XIV',
                   '15': 'XV',
                   '16': 'XVI',
                   '17': 'Mito',
                   }

def get_word_to_dbentity_id(word, nex_session):
    from src.models import Locusdbentity

    global word_to_dbentity_id
    if word_to_dbentity_id is None:
        word_to_dbentity_id = {}
        for locus in nex_session.query(Locusdbentity).all():
            word_to_dbentity_id[locus.format_name.lower()] = locus.dbentity_id
            word_to_dbentity_id[locus.display_name.lower()] = locus.dbentity_id
            word_to_dbentity_id[locus.format_name.lower() + 'p'] = locus.dbentity_id
            word_to_dbentity_id[locus.display_name.lower() + 'p'] = locus.dbentity_id

    word = word.lower()
    return None if word not in word_to_dbentity_id else word_to_dbentity_id[word]

def get_dbentity_by_name(dbentity_name, to_ignore, nex_session):
    from src.models import Locusdbentity
    if dbentity_name not in to_ignore:
        try:
            if len(dbentity_name) > 0  and dbentity_name.endswith('P'):
                int(dbentity_name[:-1])
            else:
                int(dbentity_name)
        except ValueError:
            dbentity_id = get_word_to_dbentity_id(dbentity_name, nex_session)
            return None if dbentity_id is None else nex_session.query(Locusdbentity).filter_by(dbentity_id=dbentity_id).first()
    return None


def extract_gene_names(text, name_list, alias_to_names):
    text = text.replace("/", ' ')
    text = text.replace('-', ' ')
    text = text.replace('_', ' ')
    words = text.split(' ')
    genes = []
    found = {}
    for word in words:
        if word.upper() in found:
            continue
        found[word.upper()] = 1
        if word.upper() in name_list:
            genes.append(word)
            continue
        if word.endswith('.') or word.endswith(',') or word.endswith('?') or word.endswith('-'):
            word = word[:-1]
        if word.endswith(')'):
            word = word[:-1]
        if word.startswith('('):
            word = word[1:]
        if word.upper() in found:
            continue
        found[word.upper()] = 1
        gene_name = word
        # if word.endswith('p'):
        #    gene_name = gene_name[:-1]
        if gene_name.upper() in name_list:
            genes.append(word)
        elif gene_name.upper() in alias_to_names:
            names = alias_to_names[gene_name.upper()]
            for name in names:
                genes.append(word + "=" + str(name))
            
    return genes

def link_gene_complex_names(text, to_ignore, nex_session):
    words = text.split(' ')
    new_chunks = []
    chunk_start = 0
    i = 0
    for word in words:
        dbentity_name = word
        if dbentity_name.endswith('.') or dbentity_name.endswith(',') or dbentity_name.endswith('?') or dbentity_name.endswith('-'):
            dbentity_name = dbentity_name[:-1]
        if dbentity_name.endswith(')'):
            dbentity_name = dbentity_name[:-1]
        if dbentity_name.startswith('('):
            dbentity_name = dbentity_name[1:]

        dbentity_name = dbentity_name.upper()
           
        locusObj = None
        complexObj = None
        if dbentity_name.startswith('CPX-'):
            if dbentity_name not in to_ignore: 
                from src.models import Complexdbentity
                complexObj = nex_session.query(Complexdbentity).filter_by(complex_accession=dbentity_name).first()
        else:
            locusObj = get_dbentity_by_name(dbentity_name.upper(), to_ignore, nex_session)
            
        if locusObj is not None or complexObj is not None:
            new_chunks.append(text[chunk_start: i])
            chunk_start = i + len(word) + 1
            if locusObj is not None:
                new_chunk = "<a href='" + locusObj.obj_url + "'>" + dbentity_name + "</a>"
            else:
                new_chunk = "<a href='/complex/" + dbentity_name + "'>" + dbentity_name + "</a>"
            if word[-2] == ')':
                new_chunk = new_chunk + word[-2]
            if word.endswith('.') or word.endswith(',') or word.endswith('?') or word.endswith('-') or word.endswith(')'):
                new_chunk = new_chunk + word[-1]
            if word.startswith('('):
                new_chunk = word[0] + new_chunk
            new_chunks.append(new_chunk)
        i = i + len(word) + 1
    new_chunks.append(text[chunk_start: i])
    try:
        return str(' '.join(new_chunks))
    except:
        return text

def link_gene_names(text, to_ignore, nex_session):
    words = text.split(' ')
    new_chunks = []
    chunk_start = 0
    i = 0
    for word in words:
        dbentity_name = word
        if dbentity_name.endswith('.') or dbentity_name.endswith(',') or dbentity_name.endswith('?') or dbentity_name.endswith('-'):
            dbentity_name = dbentity_name[:-1]
        if dbentity_name.endswith(')'):
            dbentity_name = dbentity_name[:-1]
        if dbentity_name.startswith('('):
            dbentity_name = dbentity_name[1:]

        dbentity = get_dbentity_by_name(dbentity_name.upper(), to_ignore, nex_session)

        if dbentity is not None:
            new_chunks.append(text[chunk_start: i])
            chunk_start = i + len(word) + 1

            new_chunk = "<a href='" + dbentity.obj_url + "'>" + dbentity_name + "</a>"
            if word[-2] == ')':
                new_chunk = new_chunk + word[-2]
            if word.endswith('.') or word.endswith(',') or word.endswith('?') or word.endswith('-') or word.endswith(')'):
                new_chunk = new_chunk + word[-1]
            if word.startswith('('):
                new_chunk = word[0] + new_chunk
            new_chunks.append(new_chunk)
        i = i + len(word) + 1
    new_chunks.append(text[chunk_start: i])
    try:
        return ' '.join(new_chunks)
    except:
        return text

relation_to_ro_id = None

def get_relation_to_ro_id(relation_type, nex_session=None):
    from src.models import Ro
    global relation_to_ro_id
    if relation_to_ro_id is None:
        if nex_session is None:
            nex_session = get_session()
        relation_to_ro_id = {}
        for relation in nex_session.query(Ro).all():
            relation_to_ro_id[relation.display_name] = relation.ro_id
            relation_to_ro_id[relation.format_name] = relation.ro_id
    return None if relation_type not in relation_to_ro_id else relation_to_ro_id[relation_type]


def link_strain_names(text, to_ignore, nex_session):
    words = text.split(' ')
    new_chunks = []
    chunk_start = 0
    i = 0
    for word in words:
        strain_name = word
        if strain_name.endswith('.') or strain_name.endswith(',') or strain_name.endswith('?') or strain_name.endswith('-'):
            strain_name = strain_name[:-1]
        if strain_name.endswith(')'):
            strain_name = strain_name[:-1]
        if strain_name.startswith('('):
            strain_name = strain_name[1:]


        strain = get_strain_by_name(strain_name.upper(), to_ignore, nex_session)

        if strain is not None:
            new_chunks.append(text[chunk_start: i])
            chunk_start = i + len(word) + 1

            new_chunk = "<a href='" + strain.link + "'>" + strain_name + "</a>"
            if word[-2] == ')':
                new_chunk = new_chunk + word[-2]
            if word.endswith('.') or word.endswith(',') or word.endswith('?') or word.endswith('-') or word.endswith(')'):
                new_chunk = new_chunk + word[-1]
            if word.startswith('('):
                new_chunk = word[0] + new_chunk
            new_chunks.append(new_chunk)
        i = i + len(word) + 1
    new_chunks.append(text[chunk_start: i])
    try:
        return ' '.join(new_chunks)
    except:
        print(text)
        return text


def sendmail(subject, body_text, receiver):
    import smtplib
    
    server = "localhost"
    sender = 'sgd-programmers@genome.stanford.edu'

    message = """\
From: %s
To: %s
Subject: %s

%s
    """ % (sender, ", ".join(receiver), subject, body_text)
    
    try:
        mailer = smtplib.SMTP(server)
        mailer.sendmail(sender, receiver, message)
    except (smtplib.SMTPConnectError):
        print("Error sending email", file=stderr)
        sys.exit(-1)
