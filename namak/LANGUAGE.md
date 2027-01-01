# Namak language reference

## Types by example

```
struct Reading { label: str, samples: u64, mean: f64 }

fn average(label: str, samples: array) -> Reading {
    var total = 0;
    for v in samples { total = total + v; }
    return Reading(label, len(samples), float(total) / float(len(samples)));
}

fn main() {
    let items = array(4, 10);
    items[2] = 15;
    let daily = average("Daily average", items);
    if starts_with(daily.label, "Daily") {
        print(daily.label);
        print(daily.samples);
        print(daily.mean);
    }
}
```

## Types and rules

- Define types and helpers before use. Provide exactly one parameterless fn main(). Helpers have typed parameters and a final return expression. There are no forward calls, recursion, global variables, shadowing or early returns.
- let binds a name. var allows reassignment of the same type. Locals are inferred. Semicolons end simple statements. Braces introduce lexical scope. Comments start with //.
- u64 is unsigned. See [checked arithmetic](docs/safety.md) for overflow checks. By default, addition, subtraction and multiplication wrap modulo 2^64. Decimal and hexadecimal literals are available. Integer division truncates. Unsigned comparisons, bitwise &, ^ and |, and % are supported.
- f64 uses binary64 floating point. Use decimal literals with digits on both sides of the point, unary minus, or float(u64). Arithmetic and comparisons require operands of the same type. Converting large integers can lose precision. Division by zero and nonfinite results are errors. The native build disables floating-point contraction. Values print with up to 17 significant digits. Exact formatting can vary between C libraries.
- bool supports true, false, !, short-circuit && and ||. Binary precedence from low to high is ||, &&, |, ^, &, equality, ordering, addition/subtraction, then multiplication/division/remainder. Operands evaluate left to right. min and max operate on u64.
- str holds immutable UTF-8 literals with JSON-style escaping. Supports variables, arguments, returns, fields, equality, starts_with, print and len in bytes. The hosted [application runtime](docs/applications.md) also supports concatenation with +, slicing and Unicode case conversion.
- array(n, initial) creates a fixed-length mutable u64 array. Use let for a handle. Handles passed or copied to another name alias the same elements. Each index is checked. Up to 33,554,432 elements per allocation site. Arrays cannot be returned or stored in records. Allocation may fail earlier when memory is limited.
- struct declares a record by value. Fields can be u64, bool, f64 or str. Construct using positional arguments in declaration order. Access fields with a dot. Reassign the entire record through a var to change it. No nested records or methods.
- bytes is an immutable view. read(i) opens the regular file named by zero-based argument i. Keep input files unchanged until program exit. The native backend maps them and retains one mapping per used argument. len, indexing, and slice(data,start,end) use byte positions and an exclusive end. number(i) parses an unsigned ASCII decimal argument.
- for i in start..end, for x in data, if/else and while are available. The loop range is captured at entry. count(data, x => condition) counts bytes satisfying a boolean condition. print emits a scalar or string followed by a newline. Missing arguments, invalid indexing and zero divisors stop the program. The runtime has no resource sandbox.

## Fixed-point reader and libraries

Use the shipped meter example on the small CSV fixture.

```sh
python3 namak.py run examples/meter.namak examples/meter.csv
python3 namak.py explain examples/meter.namak
python3 namak.py build examples/meter.namak -o meter
./meter examples/meter.csv
```

The four outputs are 2, 1, 5015 and 4215. The reader expects one header row, LF or CRLF boundaries, a literal separator byte, no quoting and a nonnegative fixed-point decimal field. column_stats(bytes, separator, zero_based_column, decimals) returns a four-element u64 array with valid rows, missing rows, sum of scaled integers and maximum. An empty field or ? counts as missing. A missing column, bad digit, overflow of a single value or a different decimal precision is an error. The number of fractional digits is 0–18. Sums use normal u64 wrapping. For three decimals, 4.215 contributes 4215. A sum of watts is not energy in kWh. This specialized reader is unsuitable for general CSV quoting or escaped newlines.

### Local libraries

Place a one-line import such as `import meterlib;` ahead of the first use. The compiler looks in the entry file's folder and its packages subfolder for meterlib.namak. Exactly one copy must exist. Helpers and types share a single namespace, must precede uses and are included once. Cycles, duplicate declarations and modules outside the root are errors. Diagnostics use expanded line numbers. Import trusted source only.

```sh
python3 namak.py add /path/to/helper.namak --project examples
python3 namak.py lock examples/meter.namak
```

The add command copies one local file into an existing project's packages directory and refuses to overwrite an existing file. Lock writes SHA-256 digests for all imported files to an entry-specific .namak.lock file. The compiler checks an existing lock on every later command. Review changes before regenerating it. This is local vendoring. There is no network registry, version solver or publisher identity verification.

### Optimization and memory

- The compiler proves a restricted class of for-loop reductions safe to split. The one statement must be acc = acc + expression. The expression can combine the loop variable, stable u64 inputs and literals using +, -, *, bitwise AND, OR and XOR. It cannot read the accumulator, index a buffer, divide, call a function or produce side effects. Both byte/array iteration and integer ranges are supported. Each worker sums independently with modulo arithmetic. Floating-point and order-dependent reductions stay serial. See moments.namak.
- The scheduler takes the smaller of CPU availability, a grain-size budget and 64. Linux uses process affinity. Windows uses the process affinity mask for its processor group. NAMAK_THREADS sets a lower positive ceiling. The number of workers includes the caller. Failure to start a helper falls back locally. Repeated parallel jobs can reuse workers. Available logical CPUs need not equal dedicated capacity. Small loops can stay serial.
- Native local arrays whose initializer and writes are proven byte-bounded can use one byte per element. The compiler rejects the change if the handle can escape or alias. Values are widened on read. Proven writes include byte literals, masks up to 255 and remainders by 1–256. Index checks remain. layout.namak shows this case. Allocation sites reuse capacity until process exit. For byte storage, if capacity exceeds 1 MiB and a subsequent request falls below one eighth, the slot is resized. This strategy depends on no recursion, no escaping array results and private storage for parallel callbacks. It is not a general garbage collector.
- Closed byte predicates are evaluated at compile time on all 256 inputs when pure and total within the compiler's evaluation budget. Single intervals use comparisons, disconnected predicates use a table. Unsafe expressions stay in the original order. The report loop selects scan or histogram based on the target and data. Bounded delimiter searches can lower to memchr. The new reader divides complete records among workers, keeps totals thread-local and can locate delimiters with AVX-512BW for supported fixed-point shapes.
- The explain command shows matched transformations. The emit command prints generated C11. Use --plain for a build without the custom pattern rewrites. Explicit library operations such as column_stats retain their own implementation. Native compilation supports --cc and --cpu portable, native or x86-64-v4. Never move a machine-specific binary to an incompatible CPU.

### Experimental backends

These commands support a deliberately small subset. The main function must bind read(0) and print a single count using an ordinary closed increment loop or a closed, total predicate of one byte, as in lines.namak, contrast.namak and classes.namak. Unsupported input fails rather than silently changing the program. Use new output paths.

```sh
python3 namak.py llvm examples/lines.namak --cc clang-19 -o count.ll
python3 namak.py llvm examples/lines.namak --cc clang-19 -o count-llvm
python3 namak.py library examples/lines.namak --cc clang-19 -o count.so
python3 namak.py opencl examples/lines.namak examples/meter.csv --device gpu
```

LLVM generates textual IR for the count loop. The executable links it to the C input driver with Clang. The Linux library command exports uint64_t namak_eval(const unsigned char *, uint64_t) using the optimized C backend. The caller supplies a valid immutable buffer. Experimental builds were tested on Linux only. The Windows bundle supports the standard interpreter and Zig C build commands. It does not include Clang or PyOpenCL.

OpenCL requires a separate Python environment with numpy, pyopencl, and a working provider for the selected device. Default GPU selection fails if no GPU is available. Select --device cpu with a CPU OpenCL provider for correctness tests. The kernel receives chunks of at most 32 MiB, computes strided private counts and returns partial counts summed by the host. The user opts in explicitly. There is no evidence yet of GPU execution speed or a break-even point for automatic offload.

## Application limits

The service is Linux loopback only, on trusted inputs. One POST /count per connection requires Host and Content-Length with at most 4 KiB of headers and 1 MiB of body. No TLS, chunked requests, persistent HTTP connections, authentication or general-purpose server hardening. Handler execution has no time limit. The input deadline does not interrupt an active computation.

The storage API is deliberately narrow. It imports one gzip member containing LF-terminated CSV with three unsigned 32-bit integer columns for group, units and unit price. Both compressed and expanded data are bounded at 64 MiB. Totals must fit signed 64 bits. Choose a new output path. The bulk report is a JSON array. The lookup statement writes a single JSON object. The backend relies on SQLite and zlib. These services and database operations are Linux native only. The Windows kit is for the core examples.

See [local web services](docs/services.md) for callbacks, tasks, HTTP and SQLite.

See [browser applications](docs/web.md) for WebAssembly, events and storage.

See [native Android development](docs/android.md) for UI controls and APK generation.

See [Namak UI](docs/ui.md) for shared screens, state and callbacks.

See [platform packaging](docs/platforms.md) for Win32, macOS and iOS outputs.

## Optional strict policy

Use `--strict` on check, run, build or emit to check unsigned arithmetic, restrict mutable handle copies and reject recursive functions. See the [safety guide](docs/safety.md) for exact scope and the separate [isolation engines](docs/isolation.md).

From 0.28, strict programs with imports require a matching module lock. Declare host operations explicitly, for example `python3 namak.py run --strict --allow read examples/lines.namak examples/meter.csv`. The [permission table](docs/safety.md#strict-permissions-in-028) lists the available groups.

## Ownership in 0.29

[Transfers, lifetime rules and JSON cloning](docs/guarantees.md) cover the strict checker. Use the [ownership example](examples/ownership.namak) to try it locally.

## Structured tasks in 0.30

See [the strict task rules](docs/guarantees.md) and [the task example](examples/tasks.namak).
