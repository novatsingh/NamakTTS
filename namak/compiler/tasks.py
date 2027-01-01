"""Structured concurrency for strict programs. Task IDs are affine bindings."""

LOCAL_ONLY = {'spawn','await_task','route','listen','page','write_text','append_text',
              'remember','recall','web_get','web_post','http_post'}
OUTPUT = {'print','write','write_bytes','print_real','print_fixed','json','archive',
          'lookup','range_report','serve'}


def nodes(value):
    if isinstance(value, (tuple,list)):
        for part in value:
            yield from nodes(part)
    elif hasattr(value,'op'):
        yield value
        yield from nodes(value.a)


def check(program):
    # Follow ordinary calls from both pool entry points. No worker can start
    # another worker, register services or mutate a shared output stream.
    seen=set()
    def worker(name):
        if name in seen:
            return
        seen.add(name)
        for node in nodes(program[name][2]):
            op, a = node.op, node.a
            if op=='call' and a[0] in program:
                worker(a[0])
            elif op=='app' and (a[0] in LOCAL_ONLY or a[0].startswith(('ui_','on_','set_'))):
                node.fail('worker effect is not permitted: '+a[0])
            elif op in OUTPUT:
                node.fail('worker effect is not permitted: '+op)

    for name, (_,_,body) in program.items():
        for node in nodes(body):
            if node.op=='app':
                if node.a[0] in ('spawn','route'):
                    index = 1 if node.a[0]=='spawn' else 3
                    worker(node.a[index].a[0].decode())
                if name!='main' and node.a[0] in ('spawn','await_task'):
                    node.fail('task handles are local to main')
            elif node.op=='serve' and node.a[4]:
                worker(node.a[0])
    # A parent must not hide an overlapping file write in a helper either.
    exclusive=set()
    for name, (_,_,body) in program.items():
        for node in nodes(body):
            if ((node.op=='app' and node.a[0] in ('listen','write_text','append_text'))
                    or node.op in ('archive','serve')
                    or (node.op=='call' and node.a[0] in exclusive)):
                exclusive.add(name)
    Flow(exclusive).block(program['main'][2])


class Flow:
    def __init__(self,exclusive):
        self.exclusive=exclusive
        self.handles=set()
        self.pending=set()

    def expr(self,node):
        if not hasattr(node,'op'):
            return
        op,a=node.op,node.a
        if self.pending and (op in ('archive','serve') or (op=='call' and a[0] in self.exclusive)):
            node.fail('join tasks before a helper with exclusive effects')
        if node in self.handles:
            node.fail('task handle cannot be copied, converted or passed to a helper')
        if op=='app':
            if a[0]=='spawn':
                node.fail('bind spawn directly with let')
            if a[0]=='await_task':
                if a[1] not in self.pending:
                    node.fail('await requires an unconsumed task binding')
                self.pending.remove(a[1])
                return
            if self.pending and a[0] in ('listen','write_text','append_text'):
                node.fail('join tasks before '+a[0])
        if op in ('&&','||'):
            self.expr(a[0])
            entry=self.pending.copy()
            self.expr(a[1])
            if self.pending!=entry:
                node.fail('cannot await conditionally in a short-circuit operand')
            return
        for child in a:
            self.expr(child)

    def block(self,body):
        created=set()
        for node in body:
            op,a=node.op,node.a
            if op=='let' and a[1].op=='app' and a[1].a[0]=='spawn':
                self.expr(a[1].a[2])
                if len(self.pending)>=64:
                    node.fail('at most 64 tasks may be pending')
                self.handles.add(a[0])
                self.pending.add(a[0])
                created.add(a[0])
            elif op=='if':
                self.expr(a[0])
                entry=self.pending.copy()
                self.block(a[1])
                left=self.pending
                self.pending=entry
                self.block(a[2])
                if self.pending!=left:
                    node.fail('both branches must join the same tasks')
            elif op in ('for','while'):
                if op=='for':
                    self.expr(a[1])
                    self.expr(a[2])
                entry=self.pending.copy()
                if op=='while':
                    self.expr(a[0])
                self.block(a[3] if op=='for' else a[1])
                if self.pending!=entry:
                    node.fail('loop must preserve pending outer tasks')
            elif op in ('borrow','borrow_mut'):
                for arg in a[3:]:
                    self.expr(arg)
                self.block(a[2])
            else:
                self.expr(node)
        unjoined=self.pending & created
        if unjoined:
            handle=min(unjoined,key=lambda h:h.a[0])
            handle.fail('unjoined task '+handle.a[1]+' at scope exit')
