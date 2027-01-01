"""Optional compile-time restrictions for Namak's mutable array handles."""

import tasks
MANAGED = frozenset(('array', 'bytebuf', 'farray'))


def check(program):
    def visit(node, active=frozenset()):
        if isinstance(node, (list, tuple)):
            for value in node:
                visit(value, active)
            return
        if not hasattr(node, 'op'):
            return
        op, args = node.op, node.a
        if op == 'let' and args[0].t in MANAGED and args[1].op == 'id':
            node.fail('strict ownership: cannot copy a mutable handle, use a scoped borrow')
        if op == 'call' and args[0] in program:
            handles = [arg for arg in args[1:] if arg.t in MANAGED]
            if len(set(handles)) != len(handles):
                node.fail('strict ownership: duplicate mutable argument')
            if any(h in active for h in handles):
                node.fail('strict ownership: cannot lend an array during iteration')
        if op in ('drop', 'store', 'borrow_mut') and args[0] in active:
            node.fail('strict ownership: array is read-only during iteration')
        if op == 'for' and args[2] is None and args[1].t in MANAGED:
            visit(args[1], active)
            visit(args[3], active | {args[1]})
            return
        visit(args, active)

    for name, (_, _, body) in program.items():
        visit(body)
        # Namak binds helpers before use, so ordinary call cycles are self calls.
        def recursion(value):
            if isinstance(value, (list, tuple)):
                for child in value:
                    recursion(child)
            elif hasattr(value, 'op'):
                if value.op == 'call' and value.a[0] == name:
                    value.fail('strict mode: use a loop instead of recursion')
                recursion(value.a)
        recursion(body)
        Lifetimes(program).block(body)
    tasks.check(program)


class Lifetimes:
    """A forward ownership pass over resolved bindings, never identifier strings.

    JSON parameters own their argument. get/item create shared loans. Moved
    bindings are joined conservatively across branches. A loop cannot consume
    an outer owner because the next trip would see an expired value.
    """
    def __init__(self, program):
        self.program = program
        self.moved = set()
        self.loans = {}
        self.locals = None
        self.arena = {}
        self.expired = set()

    def check_owner(self, node):
        if node in self.moved:
            node.fail('use after move: '+node.a[1])
        if node in self.loans:
            node.fail('borrowed JSON is read-only, use json_clone for independent ownership')
        if node in self.loans.values():
            node.fail('owner has a live JSON loan')

    def consume(self, node):
        self.check_owner(node)
        if self.locals is not None and node not in self.locals:
            node.fail('cannot move an outer JSON owner in a repeated block')
        self.moved.add(node)

    def expr(self, node, take=False):
        if not hasattr(node, 'op'):
            return None
        op, a = node.op, node.a
        if op == 'id':
            if node in self.expired:
                node.fail('arena handle used after rewind')
            if node in self.arena:
                node.fail('arena handle cannot escape its typed operation')
            if node.t == 'jsonval':
                if node in self.moved:
                    node.fail('use after move: '+a[1])
                if take:
                    self.consume(node)
                return self.loans.get(node)
            return None
        if op == 'call':
            name = a[0]
            if name in self.program:
                for arg in a[1:]:
                    self.expr(arg, arg.t == 'jsonval')
                return None
            if name in ('mark','pair'):
                node.fail('bind arena values directly with let')
            if name in ('first','second'):
                handle = a[1]
                if handle in self.expired:
                    node.fail('arena handle used after rewind')
                if self.arena.get(handle) != 'pair':
                    node.fail('expected a live pair binding')
                return None
        if op == 'app' and a[0] in ('get','item'):
            if take:
                node.fail('borrowed JSON cannot escape, use json_clone')
            parent = self.expr(a[1])
            self.expr(a[2])
            return parent or a[1]
        if op == 'app' and a[0] in ('push','put'):
            dst = a[1]
            if dst.op != 'id':
                node.fail('bind the destination to a JSON owner before mutation')
            self.check_owner(dst)
            for part in a[2:-1]:
                self.expr(part)
            self.expr(a[-1], True)
            self.check_owner(dst)
            return None
        for part in a:
            self.expr(part)
        return None

    def block(self, body, repeated=False):
        outer_locals = self.locals
        if repeated:
            self.locals = set()
        before = set(self.loans)
        saved = dict(self.arena)
        declared = set()
        markers = {}
        for node in body:
            op, a = node.op, node.a
            if op in ('let','var','set'):
                dst, value = a
                if op != 'set':
                    declared.add(dst)
                    if self.locals is not None:
                        self.locals.add(dst)
                if (value.op == 'call' and value.a[0] in ('mark','pair')
                        and value.a[0] not in self.program):
                    if op != 'let':
                        node.fail('arena handles require an immutable let binding')
                    for arg in value.a[1:]:
                        self.expr(arg)
                    if value.a[0] == 'mark':
                        markers[dst] = set(self.arena)
                    self.arena[dst] = value.a[0]
                elif dst.t == 'jsonval':
                    if op == 'set' and dst in self.loans.values():
                        node.fail('cannot replace a borrowed JSON owner')
                    loan = self.expr(value, value.op == 'id' and value not in self.loans)
                    if loan is not None:
                        if op != 'let':
                            node.fail('a JSON loan needs a scoped let binding')
                        self.loans[dst] = loan
                    self.moved.discard(dst)
                else:
                    self.expr(value)
            elif op == 'rewind':
                mark = a[0]
                if mark not in markers or self.arena.get(mark) != 'mark':
                    node.fail('rewind requires a live mark declared in this block')
                for handle in set(self.arena)-markers[mark]:
                    del self.arena[handle]
                    self.expired.add(handle)
            elif op == 'if':
                self.expr(a[0])
                entry = self.moved.copy()
                self.block(a[1])
                left = self.moved
                self.moved = entry
                self.block(a[2])
                self.moved |= left
            elif op == 'while':
                previous = self.locals
                self.locals = set()
                self.expr(a[0])
                self.block(a[1], True)
                self.locals = previous
            elif op == 'for':
                self.expr(a[1])
                self.expr(a[2])
                self.block(a[3], True)
            elif op in ('borrow','borrow_mut'):
                for arg in a[3:]:
                    self.expr(arg)
                self.block(a[2])
            elif op == 'return':
                self.expr(a[0], a[0].t == 'jsonval')
            else:
                for arg in a:
                    self.expr(arg)
        self.arena = saved
        self.locals = outer_locals
        self.moved.difference_update(declared)
        for binding in set(self.loans)-before:
            del self.loans[binding]
