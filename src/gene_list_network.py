"""Gene list tools: a network of how the genes in a list are connected.

get_list_network() returns the genes of a list and the edges between them:

- physical / genetic: BioGRID interactions, one edge per gene pair with the
  number of supporting records and references and the experiment types
- regulation: regulator -> target edges (directed)
- coexpression: pairs where one gene is among the other's top co-expressed
  genes (the per-gene JSON on S3 written by
  scripts/loading/dataset/compute_coexpression.py)
- shared_go: pairs annotated to at least go_min_shared of the same specific
  GO terms (terms with at most 100 genes, TERM_TYPES), like the locus
  page "Shared Annotations" network
- complex / pathway / phenotype / disease / domain / paper: pairs sharing
  terms of that kind (subunits of the same complex, the same YeastPathways
  pathway, mutant phenotype, Disease Ontology term, InterPro entry, or
  primary-literature paper), counting only terms small enough to be specific
  (TERM_TYPES)
- paralog: paralog pairs (locus relation "in paralogy relationship with")

With term_nodes, the shared-term kinds are drawn as term nodes linked to
their list genes instead of as gene-gene edges (the terms with the most
list genes, up to max_terms per kind).

Optionally the genes outside the list that connect the most list genes
(physical / genetic / regulation) are added as neighbors. Networks larger
than max_edges are cut down by raising the evidence threshold, then by
keeping the strongest edges of each type; the response says what was left
out.
"""
from collections import defaultdict
from sqlalchemy import text

from .gene_list_helpers import MAX_INPUT_IDENTIFIERS, _cached, coexpression_partners, get_annotation_sets, \
    get_lookup, resolve_identifiers
from .gene_list_terms import _is_normal, get_go
from .models import DBSession

EDGE_TYPES = ('physical', 'genetic', 'regulation', 'coexpression', 'shared_go', 'complex', 'pathway',
              'phenotype', 'disease', 'domain', 'paper', 'paralog')
DEFAULT_EDGE_TYPES = ('physical', 'regulation')
# Shared-term kinds: the largest term counted (genes in the genome) and how
# many shared terms make a gene-gene edge (shared_go uses go_min_shared)
TERM_TYPES = {
    'shared_go': {'max_genes': 100, 'min_shared': 2},
    'complex': {'max_genes': 200, 'min_shared': 1},
    'pathway': {'max_genes': 100, 'min_shared': 1},
    'phenotype': {'max_genes': 100, 'min_shared': 2},
    'disease': {'max_genes': 100, 'min_shared': 1},
    'domain': {'max_genes': 50, 'min_shared': 1},
    'paper': {'max_genes': 20, 'min_shared': 1},
}
DEFAULT_MAX_TERMS = 30
MAX_TERMS_LIMIT = 200
EVIDENCE_TYPES = ('physical', 'genetic', 'regulation')
EVIDENCE_STEPS = (1, 2, 3, 5, 10, 20, 50)
SMALL_LIST = 100            # lists this small default to min_evidence 1, larger ones to 2
MAX_NEIGHBORS = 100
DEFAULT_MAX_NODES = 300
DEFAULT_MAX_EDGES = 2000
MAX_EDGES_LIMIT = 5000
MAX_COEXPRESSION_GENES = 500
GO_ANNOTATION_TYPES = ('manually curated', 'high-throughput')

INTERACTION_TABLES = {'physical': 'physinteractionannotation', 'genetic': 'geninteractionannotation'}


def default_min_evidence(list_size):
    return 1 if list_size < SMALL_LIST else 2


def _int(value, name, low, high):
    try:
        value = int(value)
    except (TypeError, ValueError):
        raise ValueError('%s must be a number' % name)
    if not low <= value <= high:
        raise ValueError('%s must be between %d and %d' % (name, low, high))
    return value


def _interaction_edges(kind, ids, both_in_list):
    """{(gene1, gene2): edge} for one interaction table, gene1 < gene2."""
    where = ("a.dbentity1_id = ANY(:ids) AND a.dbentity2_id = ANY(:ids)" if both_in_list
             else "(a.dbentity1_id = ANY(:ids) OR a.dbentity2_id = ANY(:ids))")
    edges = {}
    for row in DBSession.execute(text(
            "SELECT least(a.dbentity1_id, a.dbentity2_id) AS g1, greatest(a.dbentity1_id, a.dbentity2_id) AS g2, "
            "       count(*) AS records, count(DISTINCT a.reference_id) AS refs, "
            "       array_agg(DISTINCT a.biogrid_experimental_system) AS systems, "
            "       bool_and(a.annotation_type = 'high-throughput') AS ht_only "
            "FROM nex." + INTERACTION_TABLES[kind] + " a WHERE " + where +
            " AND a.dbentity1_id <> a.dbentity2_id GROUP BY 1, 2"), {'ids': list(ids)}):
        edges[(row.g1, row.g2)] = {'type': kind, 'source': row.g1, 'target': row.g2, 'weight': row.records,
                                   'evidence': row.records, 'references': row.refs,
                                   'detail': sorted(s for s in row.systems if s), 'high_throughput_only': row.ht_only}
    return edges


def _regulation_edges(ids, both_in_list):
    """{(regulator, target): edge}."""
    where = ("regulator_id = ANY(:ids) AND target_id = ANY(:ids)" if both_in_list
             else "(regulator_id = ANY(:ids) OR target_id = ANY(:ids))")
    edges = {}
    for row in DBSession.execute(text(
            "SELECT regulator_id, target_id, count(*) AS records, count(DISTINCT reference_id) AS refs, "
            "       array_agg(DISTINCT regulation_type) AS types, array_agg(DISTINCT direction) AS directions "
            "FROM nex.regulationannotation WHERE " + where + " AND regulator_id <> target_id GROUP BY 1, 2"),
            {'ids': list(ids)}):
        directions = sorted(d for d in row.directions if d)
        edges[(row.regulator_id, row.target_id)] = {
            'type': 'regulation', 'source': row.regulator_id, 'target': row.target_id, 'weight': row.records,
            'evidence': row.records, 'references': row.refs, 'detail': sorted(t for t in row.types if t),
            'direction': directions[0] if len(directions) == 1 else ('mixed' if directions else None)}
    return edges


def _coexpression_edges(ids, loci):
    sgdids = [loci[i]['sgdid'] for i in ids]
    partners_by_gene = coexpression_partners(sgdids)
    by_sgdid = {loci[i]['sgdid']: i for i in ids}
    edges = {}
    for sgdid in sgdids:
        for partner, score, rank in partners_by_gene[sgdid]:
            if partner not in by_sgdid or partner == sgdid:
                continue
            g1, g2 = sorted((by_sgdid[sgdid], by_sgdid[partner]))
            edge = edges.get((g1, g2))
            if edge is None or score > edge['weight']:
                edges[(g1, g2)] = {'type': 'coexpression', 'source': g1, 'target': g2, 'weight': score,
                                   'score': score, 'rank': rank}
            else:
                edge['rank'] = min(edge['rank'], rank)
    return edges


def _build_papers():
    """(terms, term_genes) like get_annotation_sets() for the primary
    literature: reference -> genes it is curated as primary literature for."""
    loci = get_lookup()[0]
    terms = {}
    term_genes = defaultdict(set)
    for ref_id, name, link, locus_id in DBSession.execute(text(
            "SELECT l.reference_id, d.display_name, d.obj_url, l.dbentity_id FROM nex.literatureannotation l "
            "JOIN nex.dbentity d ON d.dbentity_id = l.reference_id "
            "WHERE l.topic = 'Primary Literature' AND l.dbentity_id IS NOT NULL")):
        if locus_id not in loci:
            continue
        if ref_id not in terms:
            terms[ref_id] = {'id': ref_id, 'display_name': name, 'link': link}
        term_genes[ref_id].add(locus_id)
    return terms, {t: frozenset(g) for t, g in term_genes.items()}


def _term_sets(kind):
    """Yield (term, genes counted for the list, genes in the genome) for the
    terms of a shared-term kind no larger than its max_genes."""
    max_genes = TERM_TYPES[kind]['max_genes']
    if kind == 'shared_go':
        terms, _, _, annotations = get_go()
        for go_id, by_type in annotations.items():
            genome = len(set().union(*by_type.values()))
            if genome <= max_genes:
                genes = set()
                for annotation_type in GO_ANNOTATION_TYPES:
                    genes |= by_type.get(annotation_type, set())
                yield terms[go_id], genes, genome
        return
    if kind == 'paper':
        terms, term_genes = _cached('network_papers', _build_papers)
    else:
        terms, term_genes, _ = get_annotation_sets(kind)
    for term_id, genes in term_genes.items():
        # a shared "normal" phenotype (e.g. "heat sensitivity: normal") connects nothing
        if kind == 'phenotype' and _is_normal(terms[term_id]['display_name'].rpartition(': ')[2]):
            continue
        if len(genes) <= max_genes:
            yield terms[term_id], genes, len(genes)


def _list_terms(kind, members):
    """[(genome size, term, sorted list genes)] for the terms with at least two list genes."""
    found = []
    for term, genes, genome in _term_sets(kind):
        in_list = genes & members
        if len(in_list) >= 2:
            found.append((genome, term, sorted(in_list)))
    return found


def _shared_term_edges(kind, members, min_shared):
    """{(gene1, gene2): edge} for gene pairs sharing at least min_shared terms."""
    shared = defaultdict(list)
    for genome, term, in_list in _list_terms(kind, members):
        for i, g1 in enumerate(in_list):
            for g2 in in_list[i + 1:]:
                shared[(g1, g2)].append((genome, term['display_name']))
    edges = {}
    for (g1, g2), terms in shared.items():
        if len(terms) < min_shared:
            continue
        terms.sort()
        edges[(g1, g2)] = {'type': kind, 'source': g1, 'target': g2, 'weight': len(terms),
                           'shared_terms': len(terms), 'detail': [name for _, name in terms[:5]]}
    return edges


def _term_nodes(kind, members, max_terms):
    """(term nodes, gene -> term edges, terms found) for the terms with the
    most list genes (the more specific first on ties), at most max_terms."""
    found = _list_terms(kind, members)
    found.sort(key=lambda t: (-len(t[2]), t[0], t[1]['display_name']))
    nodes, edges = [], []
    for genome, term, in_list in found[:max_terms]:
        node_id = 't:%s:%s' % (kind, term['id'])
        link = term.get('link')
        if kind == 'domain':
            link = 'https://www.ebi.ac.uk/interpro/entry/InterPro/%s/' % term['id']
        nodes.append({'id': node_id, 'kind': 'term', 'term_type': kind, 'name': term['display_name'],
                      'term_id': term['id'] if kind in ('shared_go', 'domain') else None, 'link': link,
                      'list_genes': len(in_list), 'genome_genes': genome})
        edges += [{'type': kind, 'source': g, 'target': node_id, 'weight': 1} for g in in_list]
    return nodes, edges, len(found)


def _paralog_edges(ids):
    edges = {}
    for g1, g2 in DBSession.execute(text(
            "SELECT DISTINCT least(lr.parent_id, lr.child_id), greatest(lr.parent_id, lr.child_id) "
            "FROM nex.locus_relation lr JOIN nex.ro r ON r.ro_id = lr.ro_id "
            "WHERE r.display_name = 'in paralogy relationship with' "
            "  AND lr.parent_id = ANY(:ids) AND lr.child_id = ANY(:ids)"), {'ids': list(ids)}):
        edges[(g1, g2)] = {'type': 'paralog', 'source': g1, 'target': g2, 'weight': 1}
    return edges


def _pick_neighbors(edges, members, count, max_new):
    """Genes outside the list connected to at least two list genes, most
    connected first."""
    reach = defaultdict(set)
    evidence = defaultdict(int)
    for edge in edges:
        a, b = edge['source'], edge['target']
        for outside, inside in ((a, b), (b, a)):
            if outside not in members and inside in members:
                reach[outside].add(inside)
                evidence[outside] += edge['evidence']
    ranked = sorted((g for g in reach if len(reach[g]) >= 2), key=lambda g: (-len(reach[g]), -evidence[g], g))
    return ranked[:min(count, max_new)], {g: len(reach[g]) for g in ranked}


def _limit_edges(edges, max_edges, min_evidence):
    """Keep at most max_edges: raise the evidence threshold of the
    interaction / regulation edges first, then keep the strongest edges of
    each type in proportion to its size."""
    notes = []
    used = min_evidence
    for step in EVIDENCE_STEPS:
        if len(edges) <= max_edges:
            break
        if step <= used:
            continue
        kept = [e for e in edges if e['type'] not in EVIDENCE_TYPES or e['evidence'] >= step]
        if len(kept) == len(edges):
            continue
        edges, used = kept, step
    if used != min_evidence:
        notes.append('evidence threshold raised to %d to fit the network' % used)
    if len(edges) > max_edges:
        by_type = defaultdict(list)
        for edge in edges:
            by_type[edge['type']].append(edge)
        total = len(edges)
        edges = []
        for kind, group in by_type.items():
            group.sort(key=lambda e: -e['weight'])
            edges += group[:max(1, max_edges * len(group) // total)]
        notes.append('only the strongest edges of each type are shown')
    return edges, used, notes


def get_list_network(body):
    if body.get('genes'):
        ids = resolve_identifiers(body['genes'])['resolved_ids']
    else:
        ids = body.get('bioent_ids') or []
    if not isinstance(ids, list) or not ids:
        raise ValueError('Pass a non-empty list of bioent_ids, or genes')
    if len(ids) > MAX_INPUT_IDENTIFIERS:
        raise ValueError('At most %d genes' % MAX_INPUT_IDENTIFIERS)
    loci = get_lookup()[0]
    ids = list(dict.fromkeys(int(i) for i in ids if int(i) in loci))
    if not ids:
        raise ValueError('None of the genes are current SGD loci')
    members = set(ids)

    edge_types = body.get('edge_types') or list(DEFAULT_EDGE_TYPES)
    unknown = set(edge_types) - set(EDGE_TYPES)
    if unknown:
        raise ValueError('Unknown edge type(s): %s' % ', '.join(sorted(unknown)))
    min_evidence = body.get('min_evidence')
    min_evidence = default_min_evidence(len(ids)) if min_evidence in (None, '') else \
        _int(min_evidence, 'min_evidence', 1, 1000)
    neighbors = _int(body.get('neighbors') or 0, 'neighbors', 0, MAX_NEIGHBORS)
    go_min_shared = _int(body.get('go_min_shared') or 2, 'go_min_shared', 1, 20)
    max_nodes = _int(body.get('max_nodes') or DEFAULT_MAX_NODES, 'max_nodes', 10, 1000)
    max_edges = _int(body.get('max_edges') or DEFAULT_MAX_EDGES, 'max_edges', 10, MAX_EDGES_LIMIT)
    term_nodes = bool(body.get('term_nodes'))
    max_terms = _int(body.get('max_terms') or DEFAULT_MAX_TERMS, 'max_terms', 1, MAX_TERMS_LIMIT)
    notes = []

    # interaction / regulation edges with at least min_evidence records whose
    # ends are both current loci; with neighbors, also edges to outside genes
    edges = []
    for kind in EVIDENCE_TYPES:
        if kind not in edge_types:
            continue
        found = _regulation_edges(ids, not neighbors) if kind == 'regulation' else \
            _interaction_edges(kind, ids, not neighbors)
        edges += [e for e in found.values()
                  if e['evidence'] >= min_evidence and e['source'] in loci and e['target'] in loci]

    neighbor_ids = []
    if neighbors:
        neighbor_ids, _ = _pick_neighbors(edges, members, neighbors, max(0, max_nodes - len(ids)))
        if len(ids) >= max_nodes:
            notes.append('no neighbors added: the list already has %d genes' % len(ids))
    shown = members | set(neighbor_ids)
    edges = [e for e in edges if e['source'] in shown and e['target'] in shown]

    if 'coexpression' in edge_types:
        if len(ids) > MAX_COEXPRESSION_GENES:
            notes.append('co-expression edges are only computed for lists of up to %d genes'
                         % MAX_COEXPRESSION_GENES)
        else:
            edges += list(_coexpression_edges(ids, loci).values())
    if 'paralog' in edge_types:
        edges += list(_paralog_edges(ids).values())
    terms = []
    for kind in TERM_TYPES:
        if kind not in edge_types:
            continue
        if term_nodes:
            found_nodes, found_edges, found = _term_nodes(kind, members, max_terms)
            terms += found_nodes
            edges += found_edges
            if found > max_terms:
                notes.append('only the %d %s terms with the most list genes are shown (of %d)'
                             % (max_terms, kind.replace('shared_', ''), found))
        else:
            min_shared = go_min_shared if kind == 'shared_go' else TERM_TYPES[kind]['min_shared']
            edges += list(_shared_term_edges(kind, members, min_shared).values())

    total_edges = len(edges)
    edges, min_evidence_used, limit_notes = _limit_edges(edges, max_edges, min_evidence)
    notes += limit_notes

    degree = defaultdict(int)
    for edge in edges:
        degree[edge['source']] += 1
        degree[edge['target']] += 1
    nodes = []
    for gene_id in ids + neighbor_ids:
        locus = loci[gene_id]
        nodes.append({'id': gene_id, 'kind': 'gene', 'name': locus['display_name'],
                      'systematic_name': locus['systematic_name'], 'link': locus['link'],
                      'description': locus['description'] or '', 'in_list': gene_id in members,
                      'degree': degree[gene_id]})
    # terms whose gene edges were all cut by max_edges are left out
    nodes += [dict(term, degree=degree[term['id']]) for term in terms if degree[term['id']]]

    counts = defaultdict(int)
    for edge in edges:
        counts[edge['type']] += 1
    return {
        'nodes': nodes,
        'edges': edges,
        'edge_types': [t for t in EDGE_TYPES if t in edge_types],
        'list_size': len(ids),
        'neighbors_added': len(neighbor_ids),
        'min_evidence': min_evidence,
        'min_evidence_used': min_evidence_used,
        'go_min_shared': go_min_shared,
        'term_nodes': term_nodes,
        'term_limits': {kind: dict(TERM_TYPES[kind], min_shared=go_min_shared if kind == 'shared_go'
                                   else TERM_TYPES[kind]['min_shared']) for kind in TERM_TYPES},
        'total_edges': total_edges,
        'shown_edges': len(edges),
        'edge_counts': dict(counts),
        'notes': notes,
    }

