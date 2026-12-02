import json
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError
import logging
import os
import time
from datetime import datetime
import sys
import importlib
importlib.reload(sys)  # Reload does the trick!
from src.models import Source, Psimi, Dbentity, Go, Taxonomy, Eco, Referencedbentity, \
       Locusdbentity, Complexdbentity, ComplexAlias, ComplexReference, \
       Interactor, LocusAlias, Complexbindingannotation, Literatureannotation, \
       Goannotation, Goslimannotation
from scripts.loading.database_session import get_session

__author__ = 'sweng66'

## Created on March 2018
## This script is used to load IntAct protein complex data into NEX2

TAXON_ID = "TAX:559292"

logging.basicConfig(format='%(message)s')
log = logging.getLogger()
log.setLevel(logging.INFO)

CREATED_BY = os.environ['DEFAULT_USER']

# all_json_url = "https://www.ebi.ac.uk/intact/complex-ws/search/*?format=json&facets=species_f&filters=species_f:(%22Saccharomyces%20cerevisiae%20\(strain%20ATCC%20204508%20/%20S288c\)%22)"

all_json_url = "https://www.ebi.ac.uk/intact/complex-ws/search/*?filters=species_f:(%22Saccharomyces%20cerevisiae%20(strain%20ATCC%20204508%20/%20S288c)%22)&facets=species_f"

detail_json_url_template = "https://www.ebi.ac.uk/intact/complex-ws/complex/REPLACE_ID_HERE"

seq_json_url_template = "https://www.ebi.ac.uk/intact/complex-ws/export/REPLACE_ID_HERE"

log_file = "scripts/loading/complex/logs/load_complex.log"


def load_complex():

    print("Getting all json data from complex portal...")
    print(datetime.now())

    # Fetched before the database reads below: those open a transaction, and
    # EBI retries can outlast the server's idle-in-transaction timeout.
    # The search endpoint returns 404/503 interchangeably while EBI is
    # overloaded, so a 404 here is transient (not "missing") -- retry it.
    all_json = get_json(all_json_url, treat_404_as_missing=False)
    elements = all_json['elements']

    nex_session = get_session()


    print("Retriving core data from database...")
    print(datetime.now())

    source_to_id = dict([(x.display_name, x.source_id) for x in nex_session.query(Source).all()])
    format_name_to_psimi_id = dict([(x.format_name, x.psimi_id) for x in nex_session.query(Psimi).all()])
    goid_to_go_id = dict([(x.goid, x.go_id) for x in nex_session.query(Go).all()])
    format_name_to_eco_id = dict([(x.format_name, x.eco_id) for x in nex_session.query(Eco).all()])
    pmid_to_reference_id = dict([(x.pmid, x.dbentity_id) for x in nex_session.query(Referencedbentity).all()])
    gene_name_to_locus_id = dict([(x.gene_name, x.dbentity_id) for x in nex_session.query(Locusdbentity).all()])
    taxon = nex_session.query(Taxonomy).filter_by(taxid=TAXON_ID).one_or_none()
    taxonomy_id = taxon.taxonomy_id

    complexAC_to_dbentity = dict([(x.format_name, x) for x in nex_session.query(Dbentity).filter_by(subclass='COMPLEX').all()])

    complexAC_to_complexdbentity = dict([(x.complex_accession, x) for x in nex_session.query(Complexdbentity).all()])
    
    format_name_to_interactor = dict([(x.format_name, x) for x in nex_session.query(Interactor).all()])

    
    print("Retriving Reference data from ComplexReference table...")
    print(datetime.now())


    complex_id_to_reference_id_list = {}
    for x in nex_session.query(ComplexReference).all():
        reference_id_list = []
        if x.complex_id in complex_id_to_reference_id_list:
            reference_id_list = complex_id_to_reference_id_list[x.complex_id]
        reference_id_list.append(x.reference_id)
        complex_id_to_reference_id_list[x.complex_id] = reference_id_list

    print("Retriving Alias data from ComplexAlias table...")
    print(datetime.now())

    complex_id_to_alias_list = {}
    for x in nex_session.query(ComplexAlias).all():
        alias_list = []
        if x.complex_id in complex_id_to_alias_list:
            alias_list =complex_id_to_alias_list[x.complex_id]
        alias_list.append((x.alias_type, x.display_name))
        complex_id_to_alias_list[x.complex_id] = alias_list
 

    fw = open(log_file, "w")

    print("Getting data from complex portal for each complex...")
    print(datetime.now())


    interactor_added = {}
    pmid_not_in_db = {}
    annotation_data = []

    found = {}
    for x in elements:
        desc = x['description'].replace("\n", " ")
        complexAC = x['complexAC']
        complexName = x['complexName']

        print("Getting data for", complexAC)
        print(datetime.now())

        detailUrl = detail_json_url_template.replace("REPLACE_ID_HERE", complexAC)
        
        y = get_json(detailUrl)
        if y == 404:
            print("Can't access:", detailUrl)
            continue

        systematicName = y['systematicName']

        intact_id = y.get("ac")

        # Fetch the sequence export here too, before this complex touches the
        # database: EBI retries can take minutes, and a transaction left open
        # that long is killed by the server's idle-in-transaction timeout.
        # Try both CPX-... and EBI-... just in case
        seq_ids = []
        if complexAC:
            seq_ids.append(complexAC)        # CPX-1717
        if intact_id and intact_id not in seq_ids:
            seq_ids.append(intact_id)        # EBI-2435077

        s = 404
        for seq_id in seq_ids:
            seqUrl = seq_json_url_template.replace("REPLACE_ID_HERE", seq_id)
            print(complexAC, ": Trying seq export:", seqUrl)
            s = get_json(seqUrl)
            if s != 404:
                break

        if s == 404:
            print("Can't access sequence export for", complexAC,
                  "– continuing without sequences.")
            s = {"data": []}   # no sequences, but don't skip participants

        aliases = []
        for synonym in y['synonyms']:
            if ('Synonym', synonym) not in aliases:
                aliases.append(('Synonym', synonym))

        properties = ""
        if y.get('properties'):
            properties = "; ".join(y['properties'])

        ecoid = None
        goid_list = []
        pmid_list = []
        for d in y['crossReferences']:
            if d['database'] == "evidence ontology":
                ecoid = d['identifier']
            if d['database'] == 'wwpdb':
                if ('PDB', d['identifier']) not in aliases:
                    aliases.append(('PDB', d['identifier']))
            if d['database'] == 'pubmed' and d['identifier'].isdigit():
                pmid_list.append(d['identifier'])
            if d['database'] == 'emdb':
                if ('EMDB', d['identifier']) not in aliases:
                    aliases.append(('EMDB', d['identifier']))
            if d['database'] =='intenz':
                if ('IntEnz', d['identifier']) not in aliases:
                    aliases.append(('IntEnz', d['identifier']))

        eco_id = format_name_to_eco_id.get(ecoid)
        if eco_id is None:
            print("The ecoid ", ecoid, " is not found in the database.")
            continue
        source = y.get('institution')
        if source == "Saccharomyces Genome Database":
            source = 'SGD'
        elif source == 'pro':
            source = 'PRO'
        source_id = None
        source_id = source_to_id.get(source)
        if source_id is None:
            print("The source ", y.get('institution'), " is not found in the database.")
            continue

        dbentity_id = None
        if complexAC in complexAC_to_dbentity:
            d = complexAC_to_dbentity[complexAC]
            dbentity_id = d.dbentity_id
            update_dbentity(nex_session, fw, complexAC, complexName, source_id, d.display_name)
            update_complexdbentity(nex_session, fw, intact_id, complexAC, systematicName, 
                                   eco_id, desc, properties, complexAC_to_complexdbentity)
            found[complexAC] = 1
        else:
            dbentity_id = insert_complexdbentity(nex_session, fw, intact_id, complexAC, complexName, 
                                                 systematicName, eco_id, desc, properties, 
                                                 source_id)

        complex_id = dbentity_id
        reference_id_list = []
        for pmid in pmid_list:
            reference_id = pmid_to_reference_id.get(int(pmid))

            print("PMID:", pmid, "reference_id:", reference_id)

            if reference_id is None:
                # Don't add the paper here: ABC's load_complex_papers.py puts
                # every Complex Portal paper into the SGD corpus and gives it
                # its SGD ID, and the paper reaches SGD through
                # load_new_references_from_abc.py. Adding it here minted a
                # second, SGD-only ID (SCRUM-6830). The paper is linked on the
                # next run, once it is in SGD.
                print("The PMID:", pmid, "is not in the REFERENCEDBENTITY table yet; skipped.")
                pmid_not_in_db.setdefault(pmid, []).append(complexAC)
                continue
            if reference_id not in reference_id_list:
                reference_id_list.append(reference_id)
            
        update_complex_reference(nex_session, fw, complex_id, reference_id_list, 
                                 source_id, complex_id_to_reference_id_list.get(complex_id))

        update_complex_alias(nex_session, fw, dbentity_id, aliases, source_id, complex_id_to_alias_list.get(complex_id))

        seq4id = {}
        for seqObj in s.get('data', []):
            if seqObj['object'] == 'interactor':
                id = seqObj['identifier']['id']
                seq4id[id] = seqObj.get('sequence')

        participants = y.get('participants', [])
        print(f"Participants for {complexAC} : {len(participants)}")

        interactor_to_id = {} 
        for idx, p in enumerate(participants, start=1):
            try:
                print(f"  RAW participant {idx}: {p}")

                format_name = p.get('identifier')
                display_name = p.get('name')
                obj_url = p.get('identifierLink')

                if obj_url is None and format_name:
                    if format_name.startswith("EBI-"):
                        obj_url = "https://www.ebi.ac.uk/complexportal/complex/search?query=" + format_name
                    elif format_name.startswith("NP_"):
                        obj_url = "https://www.ncbi.nlm.nih.gov/protein/" + format_name

                desc = p.get('description') or ""   # <- avoid None.split() crashes

                locus_id = gene_name_to_locus_id.get(display_name)
                type_id = format_name_to_psimi_id.get(p.get('interactorTypeMI'))
                role_id = format_name_to_psimi_id.get(p.get('bioRoleMI'))

                seq = seq4id.get(format_name) if format_name else None

                print(
                    "    -> parsed: format_name=", format_name,
                    " display_name=", display_name, 
                    " locus_id=", locus_id, " type_id=", type_id, " role_id=", role_id,
                    " has_seq=", bool(seq)
                )

                # your existing fallback for missing display_name, but safer:
                if not display_name or display_name == 'null':
                    locusAlias = nex_session.query(LocusAlias).filter_by(
                        display_name=format_name,
                        alias_type='UniProtKB ID'
                    ).one_or_none()
                    if locusAlias is not None and locusAlias.locus is not None:
                        display_name = locusAlias.locus.systematic_name
                        print("    -> DISPLAY_NAME from DB:", display_name)
                    elif desc:
                        display_name = desc.split(' ')[-1]
                        print("    -> DISPLAY_NAME from DESC:", display_name)
                    else:
                        print("    -> WARNING: no desc; leaving display_name as None")

                # your existing interactor logic:
                if format_name in interactor_added:
                    interactor_to_id[format_name] = interactor_added[format_name]
                    print("    -> reusing interactor_added id", interactor_added[format_name])
                elif format_name in format_name_to_interactor:
                    i = format_name_to_interactor[format_name]
                    interactor_to_id[format_name] = i.interactor_id
                    print("    -> updating existing interactor id", i.interactor_id)
                    update_interactor(
                        nex_session, fw,
                        format_name, display_name, obj_url,
                        locus_id, desc, type_id, role_id, seq, i
                    )
                else:
                    print("    -> inserting new interactor")
                    interactor_id = insert_interactor(
                        nex_session, fw,
                        format_name, display_name, obj_url,
                        desc, source_id, locus_id, type_id, role_id, seq
                    )
                    interactor_added[format_name] = interactor_id
                    interactor_to_id[format_name] = interactor_id

            except Exception as e:
                import traceback
                print(f"ERROR while processing participant {idx} for {complexAC}: {repr(e)}")
                traceback.print_exc()
                break
        nex_session.commit()  

    ## mark deleted Complex as "Deleted' 
    for complexAC in complexAC_to_dbentity:
        if complexAC not in found:
            
            # x = nex_session.query(Dbentity).filter_by(subclass='COMPLEX').filter_by(format_name=complexAC).one_or_none()
            # if x is not None:
            #    x.dbentity_status = 'Deleted'
            #    nex_session.add(x)
            #    print ("DELETE ", complexAC)
            delete_complex(nex_session, complexAC)
            
    if pmid_not_in_db:
        print("\n" + str(len(pmid_not_in_db)) + " PMID(s) not in SGD yet; their complex links were skipped:")
        for pmid in sorted(pmid_not_in_db, key=int):
            print("PMID:" + pmid + " (" + ", ".join(pmid_not_in_db[pmid]) + ")")

    fw.close()
    # nex_session.rollback()
    nex_session.commit()

    
def delete_complex(nex_session, complexAC):
   
    complex = nex_session.query(Dbentity).filter_by(subclass='COMPLEX').filter_by(format_name=complexAC).one_or_none()
    if complex is None:
        return

    print ("DELETE ", complexAC)
    
    ## delete aliases
    for x in nex_session.query(ComplexAlias).filter_by(complex_id=complex.dbentity_id).all():
        nex_session.delete(x)

    ## delete go
    for x in nex_session.query(Goannotation).filter_by(dbentity_id=complex.dbentity_id).all():
        nex_session.delete(x)
    for x in nex_session.query(Goslimannotation).filter_by(dbentity_id=complex.dbentity_id).all():
        nex_session.delete(x)
        
    ## delete reference
    for x in nex_session.query(ComplexReference).filter_by(complex_id=complex.dbentity_id).all():
        nex_session.delete(x)

    ## delete complexbindingannotation
    for x in nex_session.query(Complexbindingannotation).filter_by(complex_id=complex.dbentity_id).all():
        nex_session.delete(x)

    ## delete literatureannotation rows
    for x in nex_session.query(Literatureannotation).filter_by(dbentity_id=complex.dbentity_id).all():
        nex_session.delete(x)

    ## delete complexdbentity
    y = nex_session.query(Complexdbentity).filter_by(dbentity_id=complex.dbentity_id).one_or_none()
    nex_session.delete(y)

    ## delete dbentity row
    nex_session.delete(complex)

def insert_interactor(nex_session, fw, format_name, display_name, obj_url, desc, source_id, locus_id, type_id, role_id, seq):

    print("INSERT INTERACTOR:", format_name, display_name, obj_url, desc, source_id, locus_id, type_id, role_id, seq)
    
    if seq is None:
        seq = ""

    x = Interactor(format_name = format_name,
                   display_name = display_name,
                   obj_url = obj_url,
                   locus_id = locus_id,
                   type_id = type_id,
                   role_id = role_id,
                   description = desc,
                   residues = seq,
                   source_id = source_id,
                   created_by = CREATED_BY)

    nex_session.add(x)
    nex_session.flush()
    nex_session.refresh(x)

    fw.write("Insert a new INTERACTOR row for format_name=" + format_name + " and display_name=" + str(display_name) + "\n")

    return x.interactor_id


def update_interactor(nex_session, fw, format_name, display_name, obj_url, locus_id, desc, type_id, role_id, seq, x):
    
    print("UPDATE INTERACTOR:", format_name, display_name, obj_url, locus_id, desc, type_id, role_id, seq)

    update_hash= {}
    if display_name and display_name != x.display_name:
        update_hash['display_name'] = display_name 
    if obj_url and obj_url != x.obj_url:
        update_hash['obj_url'] = obj_url
    if locus_id and locus_id != x.locus_id:
        update_hash['locus_id'] = locus_id
    if desc and desc != x.description:
        update_hash['description'] = desc
    if type_id and type_id != x.type_id:
        update_hash['type_id'] = type_id
    if role_id and role_id != x.role_id:
        update_hash['role_id'] = role_id
    # if stoichiometry and stoichiometry != x.stoichiometry:
    #     update_hash['stoichiometry'] = stoichiometry
    if seq and str(seq) != str(x.residues):
        update_hash['residues'] = seq

    if not update_hash:
        return

    nex_session.query(Interactor).filter_by(format_name=format_name).update(update_hash)

    fw.write("Update Interactor row for format_name = " + format_name + "\n")


def insert_complex_alias(nex_session, fw, complex_id, alias_type, display_name, source_id):

    print("INSERT ALIAS:", complex_id, alias_type, display_name, source_id)
    # return

    x = ComplexAlias(complex_id = complex_id,
                     alias_type = alias_type,
                     display_name = display_name,
                     source_id = source_id,
                     created_by = CREATED_BY)

    nex_session.add(x)

    fw.write("Insert a new COMPLEX_ALIAS row for complex_id=" + str(complex_id) + " and display_name=" + display_name + "\n")


def update_complex_alias(nex_session, fw, complex_id, aliases, source_id, aliases_in_db):

    print("UPDATE ALIAS:", complex_id, aliases, source_id)
    # return

    if aliases_in_db is None:
        aliases_in_db = []

    for alias in aliases:
        if alias in aliases_in_db:
            continue
        (alias_type, display_name) = alias
        insert_complex_alias(nex_session, fw, complex_id, alias_type, display_name, source_id)

    for alias in aliases_in_db:
        if alias in aliases:
            continue
        (alias_type, display_name) = alias
        # GO-CAM aliases are maintained by load_complex_gocam_url.py (redmine 6631)
        # and are not part of the IntAct feed, so they never appear in `aliases`.
        # Skip them here; otherwise this reconcile deletes every GO-CAM link on
        # each run and the Complex GO tab's GO-CAM viewer goes blank.
        if alias_type == 'GO-CAM':
            continue
        x = nex_session.query(ComplexAlias).filter_by(complex_id=complex_id, alias_type=alias_type, display_name=display_name).one_or_none()
        nex_session.delete(x)

        fw.write("The complex_alias row for complex_id=" + str(complex_id) + " and display_name=" + display_name + " has been deleted\n")

def insert_complex_reference(nex_session, fw, complex_id, reference_id, source_id):

    print("INSERT REFERENCE:", complex_id, reference_id, source_id)
    # return

    x = ComplexReference(complex_id = complex_id,
                         reference_id = reference_id,
                         source_id = source_id,
                         created_by = CREATED_BY)

    nex_session.add(x)

    fw.write("Insert a new COMPLEX_REFERENCE row for complex_id=" + str(complex_id) + " and reference_id=" + str(reference_id) + "\n")


def update_complex_reference(nex_session, fw, complex_id, reference_id_list, source_id, reference_id_list_in_db):

    print("UPDATE REFERENCE:", complex_id, reference_id_list, source_id)
    # return
    
    if reference_id_list_in_db is None:
        reference_id_list_in_db = []

    for reference_id in reference_id_list:
        if reference_id in reference_id_list_in_db:
            continue
        insert_complex_reference(nex_session, fw, complex_id, reference_id, source_id)

    for reference_id in reference_id_list_in_db:
        if reference_id in reference_id_list:
            continue
        # x = nex_session.query(ComplexReference).filter_by(complex_id=complex_id, reference_id=reference_id).one_or_none()
        # nex_session.delete(x)

        nex_session.query(ComplexReference).filter_by(complex_id=complex_id, reference_id=reference_id).delete()

        fw.write("The complex_reference row for complex_id=" + str(complex_id) + " and reference_id=" + str(reference_id) + " has been deleted\n")


def insert_complexdbentity(nex_session, fw, intact_id, complexAC, complexName, systematicName, eco_id, desc, properties, source_id):

    print("NEW complexdbentity: ", intact_id, complexAC, complexName, systematicName, eco_id, desc, properties, source_id)
    # return

    x = Complexdbentity(format_name = complexAC,
                        display_name = complexName,
                        source_id = source_id,
                        subclass = 'COMPLEX',
                        dbentity_status = 'Active',
                        intact_id = intact_id,
                        complex_accession = complexAC,
                        systematic_name = systematicName,
                        eco_id = eco_id,
                        description = desc,
                        properties = properties,
                        created_by = CREATED_BY)

    nex_session.add(x)
    nex_session.flush()
    nex_session.refresh(x)
    
    fw.write("Insert a new COMPLEXDBENTITY row for complex_accession=" + complexAC + "\n")
    
    return x.dbentity_id


def update_dbentity(nex_session, fw, complexAC, display_name, source_id, display_name_in_db):
        
    print("UPDATE DBENTITY:", complexAC, display_name, source_id)
    # return

    if display_name_in_db == display_name:
        return
    
    nex_session.query(Dbentity).filter_by(format_name=complexAC).update({"display_name": display_name})    

    fw.write("Update dbentity.display_name to " + display_name + " for format_name = " + complexAC + "\n")
    

def update_complexdbentity(nex_session, fw, intact_id, complexAC, systematicName, eco_id, desc, properties, complexAC_to_complexdbentity):

    print("UPDATE COMPLEXDBENTITY:", intact_id, complexAC, systematicName, eco_id, desc, properties)
    # return

    x = complexAC_to_complexdbentity.get(complexAC)

    updated = 0
    if x.systematic_name != systematicName:
        x.systematic_name = systematicName
        updated = 1
    if x.eco_id != eco_id:
        x.eco_id = eco_id
        updated = 1
    if x.description != desc:
        x.description = desc
        updated = 1
    if x.properties != properties:
        updated = 1
        x.properties = properties
    if updated == 1:
        nex_session.add(x)
        fw.write("Update complexdbentity row for format_name = " + intact_id + "\n")

def get_json(url, max_retries=6, base_delay=10, max_delay=60,
             treat_404_as_missing=True):
    # Fetch and parse JSON, retrying transient failures. The EBI complex-ws
    # endpoint intermittently returns 503 ("Web service overload") -- and even
    # 404 -- while overloaded, which previously made this return the int 404 and
    # surfaced downstream as a cryptic "'int' object is not subscriptable".
    #
    # A genuine HTTP 404 on a per-complex detail/sequence call means "no such
    # record", so it is returned as the sentinel 404 (callers check `== 404`).
    # For the search call, a 404 is transient overload, not "missing", so pass
    # treat_404_as_missing=False to retry it. All other errors (503/500,
    # connection errors, non-JSON bodies) are retried with linear backoff, and a
    # persistent failure raises loudly instead of silently loading partial data.

    print("get json:", url)

    last_error = None
    for attempt in range(1, max_retries + 1):
        try:
            req = Request(url)
            res = urlopen(req)
            raw_data = res.read().decode('utf-8', "ignore")
            return json.loads(raw_data)
        except HTTPError as e:
            if e.code == 404 and treat_404_as_missing:
                return 404
            last_error = "HTTP " + str(e.code)
        except URLError as e:
            last_error = "URLError: " + str(e.reason)
        except ValueError as e:
            # Body was not valid JSON (e.g. an HTML error/overload page).
            last_error = "JSON decode error: " + str(e)

        if attempt < max_retries:
            delay = min(max_delay, base_delay * attempt)
            print("  " + str(last_error) + " (attempt " + str(attempt) + "/" +
                  str(max_retries) + "); retrying in " + str(delay) + "s...")
            time.sleep(delay)

    raise RuntimeError("get_json failed after " + str(max_retries) +
                       " attempts (" + str(last_error) + "): " + url)

if __name__ == "__main__":

    load_complex()
