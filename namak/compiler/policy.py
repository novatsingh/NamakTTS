"""Static review of host operations in the expanded, typed program."""

GROUPS = {
    'read': {'read', 'read_view', 'read_text', 'exists', 'page'},
    'write': {'write_text', 'append_text'},
    'database': {'sql_exec', 'sql_query'},
    'network': {'http_get', 'http_post', 'web_get', 'web_post'},
    'listen': {'route', 'listen', 'page'},
    'storage': {'remember', 'recall', 'ui_state'},
}
STATEMENTS = {'serve':'listen','archive':'database','lookup':'database','range_report':'database'}


def review(program, grants):
    """Review all function bodies, even if their entry point is a deferred callback."""
    def visit(node):
        if isinstance(node, (list, tuple)):
            for child in node:
                visit(child)
        elif hasattr(node, 'op'):
            op = node.op
            if op in STATEMENTS:
                group = STATEMENTS[op]
                if group not in grants:
                    node.fail(f'{op} requires --allow {group}')
            if op == 'app' or (op == 'call' and node.a[0] not in program):
                name = node.a[0]
                for group, operations in GROUPS.items():
                    if name in operations and group not in grants:
                        node.fail(f'{name} requires --allow {group}')
            visit(node.a)
    for _, _, body in program.values():
        visit(body)
