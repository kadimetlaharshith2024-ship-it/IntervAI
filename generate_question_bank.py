#!/usr/bin/env python
"""Generate comprehensive question bank seed data for multiple skills."""
import json

def generate_questions():
    """Generate comprehensive question bank for multiple skills."""
    
    # Define the skills and their topics per difficulty level
    skills_data = {
        "Java": {
            1: [
                ("OOP Fundamentals", "What is the difference between an abstract class and an interface in Java?", ["abstract class", "interface", "inheritance", "multiple inheritance"]),
                ("Collections Framework", "What is the difference between ArrayList and LinkedList in Java?", ["ArrayList", "LinkedList", "random access", "insertion deletion"]),
                ("Exception Handling", "What is the difference between checked and unchecked exceptions in Java?", ["checked exceptions", "unchecked exceptions", "compile time", "runtime"]),
                ("String Handling", "Why are String objects immutable in Java?", ["immutability", "string pool", "security", "thread safety"]),
                ("Generics", "What is the purpose of generics in Java?", ["type safety", "compile-time checking", "code reuse", "elimination of casts"]),
                ("JVM Architecture", "What are the main components of the JVM architecture?", ["class loader", "runtime data areas", "execution engine", "native method interface"]),
                ("Garbage Collection", "How does the Java garbage collector determine which objects are eligible for collection?", ["reachability", "garbage collection roots", "mark and sweep", "generations"]),
                ("Multithreading Basics", "What is the difference between a process and a thread in Java?", ["process", "thread", "memory space", "context switching", "lightweight"]),
            ],
            2: [
                ("Multithreading", "Two threads attempt to update the same shared counter. How would you prevent race conditions?", ["synchronization", "atomic operations", "volatile", "thread safety"]),
                ("Concurrency Utilities", "How would you implement a producer-consumer pattern using Java's BlockingQueue?", ["BlockingQueue", "producer-consumer", "thread coordination", "put/take"]),
                ("Thread Pools", "When would you use a fixed thread pool vs a cached thread pool in Java?", ["ExecutorService", "FixedThreadPool", "CachedThreadPool", "resource management"]),
                ("CompletableFuture", "How would you chain multiple asynchronous operations using CompletableFuture in Java?", ["CompletableFuture", "thenApply", "thenCompose", "exception handling", "async composition"]),
                ("Collections Performance", "You need to frequently insert and delete elements in the middle of a list. Which List implementation would you choose and why?", ["LinkedList", "ArrayList", "time complexity", "memory overhead", "cache locality"]),
                ("JVM Memory Model", "Explain the difference between heap and stack memory in the JVM.", ["heap", "stack", "object allocation", "primitive types", "reference types", "garbage collection"]),
            ],
            3: [
                ("JVM Internals", "Explain how the JVM's Just-In-Time (JIT) compiler optimizes hot code paths.", ["JIT compilation", "hotspot detection", "method inlining", "escape analysis", "tiered compilation"]),
                ("Garbage Collection Tuning", "How would you diagnose and resolve a Java application experiencing frequent Full GC pauses?", ["GC logs", "heap analysis", "generation sizing", "GC algorithm selection", "object allocation rate"]),
                ("Concurrency Patterns", "Design a thread-safe singleton pattern in Java using double-checked locking. What are the pitfalls?", ["singleton", "double-checked locking", "volatile", "memory visibility", "initialization safety"]),
                ("Streams API Advanced", "How would you implement a custom collector in Java Streams to group elements by a classifier and apply a downstream reduction?", ["Collector", "Collector.of", "supplier", "accumulator", "combiner", "finisher", "Characteristics"]),
                ("Memory Leaks", "How would you identify and fix a memory leak caused by a static collection holding references to objects?", ["static fields", "strong references", "heap dump", "MAT", "weak references", "lifecycle management"]),
                ("Spring Boot Internals", "How does Spring Boot's auto-configuration mechanism work? Explain the role of @Conditional annotations.", ["auto-configuration", "@ConditionalOnClass", "@ConditionalOnMissingBean", "SpringFactoriesLoader", "condition evaluation"]),
            ],
            4: [
                ("Distributed Systems", "Design a distributed caching layer for a high-traffic Java microservices architecture.", ["cache aside", "write-through", "cache invalidation", "consistency", "Redis", "distributed locking"]),
                ("System Design", "How would you design a rate-limiting mechanism for a high-throughput Java API gateway?", ["token bucket", "leaky bucket", "sliding window", "distributed rate limiting", "Redis", "concurrency"]),
                ("Event-Driven Architecture", "Design an event-driven order processing system using Kafka. How would you handle exactly-once semantics?", ["Kafka", "exactly-once", "idempotent consumers", "transactional outbox", "event sourcing", "compensating transactions"]),
                ("Database Sharding", "How would you implement horizontal sharding for a high-scale Java application using PostgreSQL?", ["sharding key", "consistent hashing", "shard routing", "cross-shard queries", "rebalancing", "middleware"]),
                ("Microservices Patterns", "Design a resilient microservices communication pattern using circuit breakers and retries.", ["circuit breaker", "retry", "timeout", "bulkhead", "fallback", "Resilience4j"]),
                ("API Gateway Design", "Design an API gateway for a Java microservices platform with authentication, rate limiting, and request routing.", ["API gateway", "authentication", "rate limiting", "routing", "Spring Cloud Gateway", "filters"]),
            ],
            5: [
                ("System Design", "How would you handle split-brain scenarios in a distributed Java application using consensus algorithms?", ["Raft", "Paxos", "split-brain", "quorum", "leader election", "consistency vs availability"]),
                ("Advanced Concurrency", "Explain the ABA problem in lock-free programming and how to solve it using atomic stamped references.", ["ABA problem", "lock-free", "CAS", "AtomicStampedReference", "atomic operations", "memory reclamation"]),
                ("JVM Internals Advanced", "How does the JVM's biased locking work, and when does it get revoked?", ["biased locking", "lock revocation", "safepoints", "thread contention", "performance optimization"]),
                ("Distributed Transactions", "Compare and contrast Two-Phase Commit (2PC), Saga, and Eventual Consistency patterns for distributed transactions in Java microservices.", ["2PC", "Saga", "eventual consistency", "compensating transactions", "orchestration", "choreography", "CAP theorem"]),
                ("Performance Optimization", "How would you systematically profile and optimize a Java application with 99th percentile latency spikes?", ["profiling", "flame graphs", "JFR", "JIT compilation", "allocation pressure", "lock contention", "GC tuning"]),
                ("Security Architecture", "Design a zero-trust security architecture for a Java-based microservices platform with mutual TLS and SPIFFE/SPIRE.", ["zero-trust", "mTLS", "SPIFFE", "SPIRE", "service mesh", "certificate rotation", "identity"]),
            ],
        },
        "Python": {
            1: [
                ("Python Basics", "What is the difference between a list and a tuple in Python?", ["list", "tuple", "mutability", "immutability", "performance"]),
                ("Data Structures", "What is the difference between a set and a dictionary in Python?", ["set", "dict", "hash table", "key-value", "unique elements"]),
                ("Functions", "What is the difference between *args and **kwargs in Python function definitions?", ["positional arguments", "keyword arguments", "variadic functions", "unpacking"]),
                ("Modules", "How do you import a specific function from a module in Python?", ["import", "from", "namespace", "aliasing"]),
                ("String Handling", "What is an f-string in Python and how does it differ from .format()?", ["f-string", "string formatting", "interpolation", "performance", "readability"]),
                ("Exception Handling", "What is the purpose of the 'else' clause in a try-except block in Python?", ["try-except-else", "exception flow", "no exception", "cleanup"]),
                ("List Comprehensions", "What is a list comprehension and how does it differ from a for loop?", ["list comprehension", "generator expression", "syntax", "performance", "readability"]),
                ("Virtual Environments", "What is the purpose of a virtual environment in Python?", ["venv", "isolation", "dependencies", "pip", "reproducibility"]),
            ],
            2: [
                ("Decorators", "How does a decorator work in Python? Write a simple timing decorator.", ["decorator", "higher-order function", "wrapper", "functools.wraps", "function metadata"]),
                ("Generators", "What is the difference between a generator and an iterator in Python?", ["generator", "iterator", "yield", "next()", "lazy evaluation", "memory efficiency"]),
                ("Context Managers", "How does the 'with' statement work in Python? Implement a custom context manager.", ["context manager", "__enter__", "__exit__", "resource management", "exception handling"]),
                ("Asyncio Basics", "What is the difference between async/await and threading in Python?", ["asyncio", "event loop", "coroutine", "concurrency", "GIL", "I/O bound"]),
                ("Dataclasses", "What are the benefits of using @dataclass in Python 3.7+?", ["dataclass", "boilerplate reduction", "__init__", "type hints", "immutability"]),
                ("Type Hinting", "How do you use type hints in Python? Explain Union, Optional, and Generic types.", ["type hints", "mypy", "Union", "Optional", "Generic", "TypeVar"]),
            ],
            3: [
                ("Asyncio Advanced", "How would you implement a rate limiter using asyncio.Semaphore in Python?", ["asyncio", "Semaphore", "rate limiting", "concurrency control", "backpressure"]),
                ("Metaprogramming", "How does __getattr__ differ from __getattribute__ in Python?", ["__getattr__", "__getattribute__", "attribute access", "descriptor protocol", "metaclass"]),
                ("C Extensions", "How would you write a C extension for Python to optimize a CPU-intensive function?", ["CPython API", "PyObject", "C extension", "GIL", "performance"]),
                ("Memory Management", "How does Python's garbage collector handle reference cycles?", ["reference counting", "garbage collector", "generations", "gc module", "weakref"]),
                ("Testing", "How would you implement property-based testing in Python using hypothesis?", ["property-based testing", "hypothesis", "generators", "shrinking", "edge cases"]),
                ("Performance Profiling", "How would you profile a Python application to identify performance bottlenecks?", ["cProfile", "snakeviz", "py-spy", "flame graphs", "memory profiler", "line profiler"]),
            ],
            4: [
                ("Distributed Systems", "Design a distributed task queue in Python using Celery and Redis.", ["Celery", "Redis", "task queue", "distributed workers", "result backend", "monitoring"]),
                ("System Design", "How would you design a high-throughput data processing pipeline in Python using asyncio?", ["asyncio", "pipeline", "backpressure", "batching", "throughput", "error handling"]),
                ("Microservices", "How would you implement service discovery for Python microservices using Consul?", ["service discovery", "Consul", "health checks", "DNS", "load balancing"]),
                ("API Design", "Design a RESTful API with FastAPI including validation, authentication, and rate limiting.", ["FastAPI", "Pydantic", "OAuth2", "JWT", "rate limiting", "OpenAPI"]),
                ("Event Streaming", "How would you implement an event sourcing pattern in Python using Kafka?", ["Kafka", "event sourcing", "event store", "consumer groups", "exactly-once"]),
                ("Caching Strategy", "Design a multi-level caching strategy for a Python web application using Redis and local cache.", ["Redis", "local cache", "cache invalidation", "TTL", "write-through", "cache aside"]),
            ],
            5: [
                ("Advanced Concurrency", "Explain the GIL in Python and how to achieve true parallelism for CPU-bound tasks.", ["GIL", "global interpreter lock", "multiprocessing", "threading", "subinterpreters", "nogil"]),
                ("Advanced Asyncio", "How would you implement a custom event loop policy in asyncio for specialized scheduling?", ["event loop", "policy", "custom scheduler", "task scheduling", "priority queue"]),
                ("Memory Optimization", "How would you optimize memory usage in a Python application processing large datasets?", ["generators", "iterators", "chunking", "memory mapping", "numpy", "pandas", "parquet"]),
                ("Distributed Tracing", "Implement distributed tracing for a Python microservices architecture using OpenTelemetry.", ["OpenTelemetry", "distributed tracing", "spans", "context propagation", "Jaeger", "Zipkin"]),
                ("Security", "Implement a zero-trust authentication system for Python services using SPIFFE/SPIRE.", ["zero-trust", "SPIFFE", "SPIRE", "mTLS", "workload identity", "certificate rotation"]),
                ("Chaos Engineering", "Design a chaos engineering experiment for a Python-based distributed system.", ["chaos engineering", "failure injection", "latency injection", "fault injection", "steady state", "hypothesis"]),
            ],
        },
        "JavaScript": {
            1: [
                ("JS Basics", "What is the difference between let, const, and var in JavaScript?", ["let", "const", "var", "block scope", "function scope", "hoisting", "temporal dead zone"]),
                ("Data Types", "What are the primitive types in JavaScript?", ["primitive types", "string", "number", "boolean", "null", "undefined", "symbol", "bigint"]),
                ("Functions", "What is the difference between a function declaration and a function expression?", ["function declaration", "function expression", "hoisting", "arrow function", "IIFE"]),
                ("Objects", "How do you create an object in JavaScript? Explain object literal vs constructor.", ["object literal", "constructor", "Object.create", "prototype", "class syntax"]),
                ("Arrays", "What is the difference between map, filter, and reduce in JavaScript arrays?", ["map", "filter", "reduce", "higher-order functions", "immutability", "chaining"]),
                ("Promises", "What is a Promise in JavaScript and how does it handle asynchronous operations?", ["Promise", "pending", "fulfilled", "rejected", "then", "catch", "finally"]),
                ("Async/Await", "How does async/await work in JavaScript? How does it relate to Promises?", ["async", "await", "syntax sugar", "try-catch", "error handling", "sequential vs parallel"]),
                ("Modules", "What is the difference between CommonJS and ES Modules in JavaScript?", ["CommonJS", "ES Modules", "require", "import", "export", "dynamic import"]),
            ],
            2: [
                ("Closures", "What is a closure in JavaScript? Provide a practical example.", ["closure", "lexical scoping", "function scope", "private variables", "factory functions"]),
                ("Event Loop", "Explain the JavaScript event loop and the difference between macro and micro tasks.", ["event loop", "call stack", "task queue", "microtask queue", "setTimeout", "Promise", "process.nextTick"]),
                ("Prototypes", "How does prototypal inheritance work in JavaScript?", ["prototype", "__proto__", "Object.create", "constructor", "prototype chain", "Object.getPrototypeOf"]),
                ("This Binding", "Explain the four rules of 'this' binding in JavaScript.", ["default binding", "implicit binding", "explicit binding", "new binding", "arrow functions", "lexical this"]),
                ("Array Methods", "When would you use reduce vs forEach vs map in JavaScript?", ["reduce", "forEach", "map", "accumulator", "side effects", "transformation"]),
                ("Error Handling", "How do you handle errors in asynchronous JavaScript code?", ["try-catch", "Promise.catch", "async/await try-catch", "error boundaries", "unhandled rejection"]),
            ],
            3: [
                ("Advanced Closures", "Implement a memoization function in JavaScript using closures.", ["memoization", "closure", "caching", "pure functions", "performance optimization"]),
                ("Async Patterns", "How would you implement a retry mechanism with exponential backoff for failed API calls?", ["retry", "exponential backoff", "Promise", "async/await", "jitter", "max retries"]),
                ("Proxy", "How does the Proxy object work in JavaScript? Implement a validation proxy.", ["Proxy", "handler", "traps", "get", "set", "validation", "reactivity"]),
                ("Web Workers", "How would you offload CPU-intensive work to a Web Worker in JavaScript?", ["Web Worker", "postMessage", "transferable objects", "SharedArrayBuffer", "offscreen canvas"]),
                ("Service Workers", "How does a Service Worker enable offline functionality in a PWA?", ["Service Worker", "cache", "fetch event", "install", "activate", "offline first", "caching strategies"]),
                ("TypeScript", "How does TypeScript's type system differ from JavaScript? Explain generics and conditional types.", ["TypeScript", "static typing", "generics", "conditional types", "mapped types", "utility types"]),
            ],
            4: [
                ("Frontend Architecture", "Design a state management architecture for a large React application using Redux Toolkit.", ["Redux Toolkit", "slice", "createAsyncThunk", "RTK Query", "normalization", "selectors"]),
                ("System Design", "Design a real-time collaborative editing system using WebSockets and Operational Transform.", ["WebSocket", "Operational Transform", "CRDT", "conflict resolution", "real-time", "presence"]),
                ("Micro-frontends", "How would you implement a micro-frontend architecture using Module Federation?", ["Module Federation", "Webpack 5", "remoteEntry", "shared dependencies", "versioning", "independent deployment"]),
                ("Performance", "How would you optimize the bundle size and load time of a large React application?", ["code splitting", "lazy loading", "tree shaking", "bundle analyzer", "dynamic import", "prefetch"]),
                ("Testing", "Design a comprehensive testing strategy for a React application using Jest and React Testing Library.", ["Jest", "React Testing Library", "unit tests", "integration tests", "E2E tests", "Cypress", "MSW"]),
                ("CI/CD", "Design a CI/CD pipeline for a monorepo JavaScript project using GitHub Actions.", ["GitHub Actions", "monorepo", "caching", "matrix builds", "artifact upload", "deployment"]),
            ],
            5: [
                ("Advanced Architecture", "Design a plugin architecture for a JavaScript application supporting dynamic loading and unloading.", ["plugin system", "dynamic import", "module federation", "lifecycle hooks", "dependency injection", "sandboxing"]),
                ("Compiler Design", "How does the V8 JavaScript engine optimize hot code paths? Explain TurboFan and Ignition.", ["V8", "Ignition", "TurboFan", "JIT compilation", "deoptimization", "hidden classes", "inline caching"]),
                ("Distributed Systems", "Design a conflict-free replicated data type (CRDT) for a collaborative JavaScript application.", ["CRDT", "eventual consistency", "commutative", "associative", "idempotent", "state-based", "operation-based"]),
                ("Security", "Implement a Content Security Policy (CSP) and Subresource Integrity (SRI) for a JavaScript application.", ["CSP", "SRI", "nonce", "hash", "trusted types", "XSS prevention", "clickjacking"]),
                ("Performance", "How would you implement a custom virtual DOM diffing algorithm for a lightweight UI library?", ["virtual DOM", "diffing algorithm", "reconciliation", "key", "fiber", "work loop", "priority lanes"]),
                ("WebAssembly", "How would you integrate WebAssembly modules into a JavaScript application for performance-critical code?", ["WebAssembly", "wasm", "Emscripten", "Rust", "Go", "AssemblyScript", "memory", "imports/exports"]),
            ],
        },
        "TypeScript": {
            1: [
                ("TS Basics", "What is TypeScript and how does it differ from JavaScript?", ["TypeScript", "static typing", "compilation", "JavaScript superset", "type inference"]),
                ("Types", "What are the basic types in TypeScript?", ["primitive types", "any", "unknown", "never", "void", "null", "undefined", "tuple", "enum"]),
                ("Interfaces", "What is the difference between an interface and a type alias in TypeScript?", ["interface", "type alias", "declaration merging", "extends", "implements", "intersection", "union"]),
                ("Generics", "What are generics in TypeScript and how do you use them?", ["generics", "type parameters", "constraints", "default types", "generic functions", "generic classes"]),
                ("Union/Intersection", "What are union and intersection types in TypeScript?", ["union types", "intersection types", "discriminated unions", "type narrowing", "exhaustiveness checking"]),
                ("Type Guards", "What are type guards in TypeScript and how do you create custom type guards?", ["type guard", "typeof", "instanceof", "in operator", "user-defined type guards", "predicate"]),
                ("Utility Types", "Explain the common utility types in TypeScript: Partial, Required, Pick, Omit, Record.", ["Partial", "Required", "Pick", "Omit", "Record", "Exclude", "Extract", "NonNullable", "ReturnType"]),
                ("Configuration", "What are the important compiler options in tsconfig.json?", ["strict", "noImplicitAny", "strictNullChecks", "target", "module", "moduleResolution", "esModuleInterop"]),
            ],
            2: [
                ("Advanced Types", "What are conditional types in TypeScript? Explain the 'infer' keyword.", ["conditional types", "infer", "distributive conditional types", "type inference", "template literal types"]),
                ("Mapped Types", "What are mapped types in TypeScript? Explain keyof and in operators.", ["mapped types", "keyof", "in", "readonly", "optional", "template literal types", "mapped type modifiers"]),
                ("Declaration Merging", "How does declaration merging work in TypeScript?", ["declaration merging", "interface merging", "namespace merging", "module augmentation", "global augmentation"]),
                ("Module System", "How does TypeScript's module system work with ES Modules and CommonJS?", ["ES Modules", "CommonJS", "import/export", "require", "namespace", "triple-slash directives"]),
                ("Decorators", "How do decorators work in TypeScript? Explain the difference between experimental and standard decorators.", ["decorators", "experimental decorators", "standard decorators", "metadata", "reflect-metadata", "class decorators", "property decorators"]),
                ("Type Inference", "How does TypeScript's type inference work? Explain best practices for explicit vs implicit typing.", ["type inference", "contextual typing", "best common type", "control flow analysis", "narrowing"]),
            ],
            3: [
                ("Advanced Generics", "How do you implement a type-safe builder pattern using TypeScript generics?", ["builder pattern", "generics", "method chaining", "fluent API", "type safety", "phantom types"]),
                ("Template Literal Types", "How do template literal types work in TypeScript 4.1+? Provide practical examples.", ["template literal types", "string manipulation", "pattern matching", "recursive types", "inference"]),
                ("Recursive Types", "How do you define recursive types in TypeScript? Implement a type-safe JSON type.", ["recursive types", "JSON type", "self-referencing", "type aliases", "circular references"]),
                ("Type-Level Programming", "How do you implement a type-level factorial or fibonacci in TypeScript?", ["type-level computation", "recursive types", "conditional types", "tuple manipulation", "type operators"]),
                ("Module Federation", "How do you configure TypeScript for Module Federation in a micro-frontend architecture?", ["Module Federation", "Webpack 5", "shared dependencies", "type declarations", "remote types", "exposes"]),
                ("Performance", "How do you optimize TypeScript compilation speed for large projects?", ["incremental compilation", "project references", "skipLibCheck", "isolatedModules", "build mode", "watch mode"]),
            ],
            4: [
                ("Architecture", "Design a type-safe plugin system for a TypeScript application.", ["plugin system", "type-safe", "dependency injection", "interface segregation", "factory pattern", "module augmentation"]),
                ("API Design", "How do you design a type-safe REST API client using TypeScript and fetch?", ["type-safe API", "OpenAPI", "code generation", "type guards", "response validation", "Zod", "io-ts"]),
                ("State Management", "Design a type-safe state management solution for a React application using Zustand or Redux Toolkit.", ["Zustand", "Redux Toolkit", "type-safe", "selectors", "middleware", "devtools", "persistence"]),
                ("Testing", "How do you write type-safe tests for TypeScript code using Jest and Testing Library?", ["Jest", "Testing Library", "type-safe testing", "mock types", "spy types", "snapshot testing"]),
                ("Migration", "How do you migrate a large JavaScript codebase to TypeScript incrementally?", ["incremental migration", "allowJs", "checkJs", "strict mode", "type declarations", "definitelyTyped"]),
                ("Monorepo", "How do you configure TypeScript for a monorepo with shared packages?", ["monorepo", "project references", "composite", "declarationMap", "shared tsconfig", "path aliases"]),
            ],
            5: [
                ("Advanced Metaprogramming", "Implement a type-safe dependency injection container using TypeScript's type system.", ["dependency injection", "container", "inversion of control", "type-safe", "decorators", "reflect-metadata", "lifecycle"]),
                ("Compiler API", "How do you use the TypeScript Compiler API to build custom linting rules?", ["Compiler API", "AST", "SourceFile", "Transformer", "Diagnostic", "LanguageService", "Program"]),
                ("Advanced Patterns", "Implement a type-safe event emitter with discriminated union events in TypeScript.", ["event emitter", "discriminated unions", "type-safe", "listener", "once", "off", "strict event types"]),
                ("Library Design", "How do you design a TypeScript library with excellent developer experience and type safety?", ["library design", "public API", "internal types", "declaration files", "package exports", "side effects", "peer dependencies"]),
                ("Type System Limits", "What are the limitations of TypeScript's type system? When do you need runtime validation?", ["type system limits", "soundness", "unsoundness", "any", "type assertions", "runtime validation", "Zod", "io-ts"]),
                ("Future TS", "What are the upcoming features in TypeScript 5.x and beyond that will impact library authors?", ["TypeScript 5.x", "decorators", "const type parameters", "import attributes", "module detection", "isolatedDeclarations"]),
            ],
        },
        "SQL": {
            1: [
                ("SQL Basics", "What is the difference between INNER JOIN and LEFT JOIN in SQL?", ["INNER JOIN", "LEFT JOIN", "matching rows", "NULL values", "Venn diagram"]),
                ("Data Types", "What are the common numeric data types in SQL?", ["INTEGER", "BIGINT", "DECIMAL", "NUMERIC", "FLOAT", "REAL", "precision", "scale"]),
                ("Filtering", "What is the difference between WHERE and HAVING clauses?", ["WHERE", "HAVING", "row filtering", "group filtering", "aggregate functions"]),
                ("Aggregation", "What are the common aggregate functions in SQL?", ["COUNT", "SUM", "AVG", "MIN", "MAX", "GROUP BY", "DISTINCT"]),
                ("Subqueries", "What is a subquery in SQL and when would you use one?", ["subquery", "nested query", "correlated subquery", "EXISTS", "IN", "scalar subquery"]),
                ("Constraints", "What are the common constraints in SQL?", ["PRIMARY KEY", "FOREIGN KEY", "UNIQUE", "NOT NULL", "CHECK", "DEFAULT"]),
                ("Indexes", "What is an index in SQL and how does it improve query performance?", ["index", "B-tree", "clustered", "non-clustered", "covering index", "query optimizer"]),
                ("Transactions", "What is a transaction in SQL and what are ACID properties?", ["transaction", "ACID", "atomicity", "consistency", "isolation", "durability"]),
            ],
            2: [
                ("Joins", "Explain the difference between CROSS JOIN and FULL OUTER JOIN.", ["CROSS JOIN", "FULL OUTER JOIN", "Cartesian product", "matching rows", "NULL padding"]),
                ("Window Functions", "What are window functions in SQL? Explain ROW_NUMBER, RANK, and DENSE_RANK.", ["window functions", "OVER clause", "PARTITION BY", "ORDER BY", "ROW_NUMBER", "RANK", "DENSE_RANK", "LAG", "LEAD"]),
                ("CTEs", "What is a Common Table Expression (CTE) and when would you use it?", ["CTE", "WITH clause", "recursive CTE", "readability", "modularity", "recursion"]),
                ("Normalization", "Explain the first three normal forms (1NF, 2NF, 3NF) in database design.", ["1NF", "2NF", "3NF", "functional dependency", "partial dependency", "transitive dependency", "anomalies"]),
                ("Query Optimization", "How would you analyze and optimize a slow SQL query?", ["EXPLAIN", "execution plan", "index usage", "statistics", "query rewrite", "parameter sniffing"]),
                ("Locking", "What are the different isolation levels in SQL and how do they prevent concurrency issues?", ["READ UNCOMMITTED", "READ COMMITTED", "REPEATABLE READ", "SERIALIZABLE", "dirty read", "non-repeatable read", "phantom read"]),
            ],
            3: [
                ("Advanced Window Functions", "How do you use window functions to calculate running totals and moving averages?", ["window frame", "ROWS BETWEEN", "RANGE BETWEEN", "UNBOUNDED PRECEDING", "CURRENT ROW", "running total", "moving average"]),
                ("Recursive Queries", "How do you write a recursive CTE to traverse a hierarchical data structure?", ["recursive CTE", "anchor member", "recursive member", "hierarchy", "org chart", "bill of materials", "max recursion"]),
                ("Pivot/Unpivot", "How do you pivot and unpivot data in SQL?", ["PIVOT", "UNPIVOT", "CASE expression", "dynamic SQL", "column to row", "row to column"]),
                ("JSON Support", "How do you query and manipulate JSON data in PostgreSQL/MySQL?", ["JSON", "JSONB", "->", "->>", "jsonb_extract", "jsonb_set", "jsonb_array_elements", "indexing JSON"]),
                ("Full-Text Search", "How do you implement full-text search in PostgreSQL?", ["tsvector", "tsquery", "GIN index", "to_tsvector", "to_tsquery", "ranking", "highlighting"]),
                ("Partitioning", "How does table partitioning work in PostgreSQL? What are the benefits?", ["partitioning", "range partition", "list partition", "hash partition", "partition pruning", "maintenance", "performance"]),
            ],
            4: [
                ("Distributed SQL", "How does distributed SQL (e.g., CockroachDB, Spanner) achieve consistency and availability?", ["distributed SQL", "consensus", "Raft", "Paxos", "strong consistency", "horizontal scaling", "geo-distribution"]),
                ("NewSQL", "What is NewSQL and how does it differ from traditional SQL and NoSQL?", ["NewSQL", "horizontal scaling", "strong consistency", "distributed transactions", "Google Spanner", "CockroachDB", "YugabyteDB"]),
                ("Time-Series", "How would you design a database schema for time-series data in SQL?", ["time-series", "hypertables", "continuous aggregates", "compression", "retention policies", "TimescaleDB", "InfluxDB"]),
                ("Graph Queries", "How do you model and query graph data in SQL?", ["graph", "adjacency list", "nested sets", "closure table", "recursive CTE", "shortest path", "PageRank"]),
                ("Audit Logging", "How would you implement an audit logging system using SQL triggers?", ["triggers", "audit log", "FOR EACH ROW", "OLD/NEW", "transaction context", "immutable logs", "compliance"]),
                ("Multi-tenancy", "How would you implement multi-tenancy in a SQL database?", ["multi-tenancy", "shared schema", "separate schema", "separate database", "row-level security", "discriminator column", "RLS"]),
            ],
            5: [
                ("Advanced Optimization", "How would you optimize a complex SQL query with multiple joins and subqueries for a high-throughput system?", ["join order", "hash join", "merge join", "nested loop", "statistics", "histograms", "adaptive query processing", "plan forcing"]),
                ("Consistency Models", "Compare and contrast linearizability, sequential consistency, and eventual consistency in distributed databases.", ["linearizability", "sequential consistency", "eventual consistency", "causal consistency", "read your writes", "monotonic reads"]),
                ("Query Planning", "How does a query optimizer work? Explain cost-based optimization vs rule-based optimization.", ["query optimizer", "cost-based", "rule-based", "statistics", "cardinality estimation", "join enumeration", "memo structure", "Cascades framework"]),
                ("Storage Engines", "Compare and contrast the storage architectures of PostgreSQL, MySQL, and SQL Server.", ["storage engine", "B-tree", "LSM-tree", "heap", "clustered index", "MVCC", "WAL", "checkpoint", "vacuum"]),
                ("Distributed Transactions", "How do distributed transactions work in NewSQL databases? Compare 2PC, Paxos, and Raft.", ["distributed transactions", "2PC", "Paxos", "Raft", "consensus", "linearizability", "availability", "CAP theorem"]),
                ("Database Internals", "How does a database execute a query from parsing to result delivery?", ["parser", "analyzer", "optimizer", "planner", "executor", "storage engine", "buffer pool", "lock manager", "log manager"]),
            ],
        },
        "Python": {
            1: [
                ("Python Basics", "What is the difference between a list and a tuple in Python?", ["list", "tuple", "mutability", "immutability", "performance"]),
                ("Data Structures", "What is the difference between a set and a dictionary in Python?", ["set", "dict", "hash table", "key-value", "unique elements"]),
                ("Functions", "What is the difference between *args and **kwargs in Python function definitions?", ["positional arguments", "keyword arguments", "variadic functions", "unpacking"]),
                ("Modules", "How do you import a specific function from a module in Python?", ["import", "from", "namespace", "aliasing"]),
                ("String Handling", "What is an f-string in Python and how does it differ from .format()?", ["f-string", "string formatting", "interpolation", "performance", "readability"]),
                ("Exception Handling", "What is the purpose of the 'else' clause in a try-except block in Python?", ["try-except-else", "exception flow", "no exception", "cleanup"]),
                ("List Comprehensions", "What is a list comprehension and how does it differ from a for loop?", ["list comprehension", "generator expression", "syntax", "performance", "readability"]),
                ("Virtual Environments", "What is the purpose of a virtual environment in Python?", ["venv", "isolation", "dependencies", "pip", "reproducibility"]),
            ],
            2: [
                ("Decorators", "How does a decorator work in Python? Write a simple timing decorator.", ["decorator", "higher-order function", "wrapper", "functools.wraps", "function metadata"]),
                ("Generators", "What is the difference between a generator and an iterator in Python?", ["generator", "iterator", "yield", "next()", "lazy evaluation", "memory efficiency"]),
                ("Context Managers", "How does the 'with' statement work in Python? Implement a custom context manager.", ["context manager", "__enter__", "__exit__", "resource management", "exception handling"]),
                ("Asyncio Basics", "What is the difference between async/await and threading in Python?", ["asyncio", "event loop", "coroutine", "concurrency", "GIL", "I/O bound"]),
                ("Dataclasses", "What are the benefits of using @dataclass in Python 3.7+?", ["dataclass", "boilerplate reduction", "__init__", "type hints", "immutability"]),
                ("Type Hinting", "How do you use type hints in Python? Explain Union, Optional, and Generic types.", ["type hints", "mypy", "Union", "Optional", "Generic", "TypeVar"]),
            ],
            3: [
                ("Asyncio Advanced", "How would you implement a rate limiter using asyncio.Semaphore in Python?", ["asyncio", "Semaphore", "rate limiting", "concurrency control", "backpressure"]),
                ("Metaprogramming", "How does __getattr__ differ from __getattribute__ in Python?", ["__getattr__", "__getattribute__", "attribute access", "descriptor protocol", "metaclass"]),
                ("C Extensions", "How would you write a C extension for Python to optimize a CPU-intensive function?", ["CPython API", "PyObject", "C extension", "GIL", "performance"]),
                ("Memory Management", "How does Python's garbage collector handle reference cycles?", ["reference counting", "garbage collector", "generations", "gc module", "weakref"]),
                ("Testing", "How would you implement property-based testing in Python using hypothesis?", ["property-based testing", "hypothesis", "generators", "shrinking", "edge cases"]),
                ("Performance Profiling", "How would you profile a Python application to identify performance bottlenecks?", ["cProfile", "snakeviz", "py-spy", "flame graphs", "memory profiler", "line profiler"]),
            ],
            4: [
                ("Distributed Systems", "Design a distributed task queue in Python using Celery and Redis.", ["Celery", "Redis", "task queue", "distributed workers", "result backend", "monitoring"]),
                ("System Design", "How would you design a high-throughput data processing pipeline in Python using asyncio?", ["asyncio", "pipeline", "backpressure", "batching", "throughput", "error handling"]),
                ("Microservices", "How would you implement service discovery for Python microservices using Consul?", ["service discovery", "Consul", "health checks", "DNS", "load balancing"]),
                ("API Design", "Design a RESTful API with FastAPI including validation, authentication, and rate limiting.", ["FastAPI", "Pydantic", "OAuth2", "JWT", "rate limiting", "OpenAPI"]),
                ("Event Streaming", "How would you implement an event sourcing pattern in Python using Kafka?", ["Kafka", "event sourcing", "event store", "consumer groups", "exactly-once"]),
                ("Caching Strategy", "Design a multi-level caching strategy for a Python web application using Redis and local cache.", ["Redis", "local cache", "cache invalidation", "TTL", "write-through", "cache aside"]),
            ],
            5: [
                ("Advanced Concurrency", "Explain the GIL in Python and how to achieve true parallelism for CPU-bound tasks.", ["GIL", "global interpreter lock", "multiprocessing", "threading", "subinterpreters", "nogil"]),
                ("Advanced Asyncio", "How would you implement a custom event loop policy in asyncio for specialized scheduling?", ["event loop", "policy", "custom scheduler", "task scheduling", "priority queue"]),
                ("Memory Optimization", "How would you optimize memory usage in a Python application processing large datasets?", ["generators", "iterators", "chunking", "memory mapping", "numpy", "pandas", "parquet"]),
                ("Distributed Tracing", "Implement distributed tracing for a Python microservices architecture using OpenTelemetry.", ["OpenTelemetry", "distributed tracing", "spans", "context propagation", "Jaeger", "Zipkin"]),
                ("Security", "Implement a zero-trust authentication system for Python services using SPIFFE/SPIRE.", ["zero-trust", "SPIFFE", "SPIRE", "mTLS", "workload identity", "certificate rotation"]),
                ("Chaos Engineering", "Design a chaos engineering experiment for a Python-based distributed system.", ["chaos engineering", "failure injection", "latency injection", "fault injection", "steady state", "hypothesis"]),
            ],
        },
        "JavaScript": {
            1: [
                ("JS Basics", "What is the difference between let, const, and var in JavaScript?", ["let", "const", "var", "block scope", "function scope", "hoisting", "temporal dead zone"]),
                ("Data Types", "What are the primitive types in JavaScript?", ["primitive types", "string", "number", "boolean", "null", "undefined", "symbol", "bigint"]),
                ("Functions", "What is the difference between a function declaration and a function expression?", ["function declaration", "function expression", "hoisting", "arrow function", "IIFE"]),
                ("Objects", "How do you create an object in JavaScript? Explain object literal vs constructor.", ["object literal", "constructor", "Object.create", "prototype", "class syntax"]),
                ("Arrays", "What is the difference between map, filter, and reduce in JavaScript arrays?", ["map", "filter", "reduce", "higher-order functions", "immutability", "chaining"]),
                ("Promises", "What is a Promise in JavaScript and how does it handle asynchronous operations?", ["Promise", "pending", "fulfilled", "rejected", "then", "catch", "finally"]),
                ("Async/Await", "How does async/await work in JavaScript? How does it relate to Promises?", ["async", "await", "syntax sugar", "try-catch", "error handling", "sequential vs parallel"]),
                ("Modules", "What is the difference between CommonJS and ES Modules in JavaScript?", ["CommonJS", "ES Modules", "require", "import", "export", "dynamic import"]),
            ],
            2: [
                ("Closures", "What is a closure in JavaScript? Provide a practical example.", ["closure", "lexical scoping", "function scope", "private variables", "factory functions"]),
                ("Event Loop", "Explain the JavaScript event loop and the difference between macro and micro tasks.", ["event loop", "call stack", "task queue", "microtask queue", "setTimeout", "Promise", "process.nextTick"]),
                ("Prototypes", "How does prototypal inheritance work in JavaScript?", ["prototype", "__proto__", "Object.create", "constructor", "prototype chain", "Object.getPrototypeOf"]),
                ("This Binding", "Explain the four rules of 'this' binding in JavaScript.", ["default binding", "implicit binding", "explicit binding", "new binding", "arrow functions", "lexical this"]),
                ("Array Methods", "When would you use reduce vs forEach vs map in JavaScript?", ["reduce", "forEach", "map", "accumulator", "side effects", "transformation"]),
                ("Error Handling", "How do you handle errors in asynchronous JavaScript code?", ["try-catch", "Promise.catch", "async/await try-catch", "error boundaries", "unhandled rejection"]),
            ],
            3: [
                ("Advanced Closures", "Implement a memoization function in JavaScript using closures.", ["memoization", "closure", "caching", "pure functions", "performance optimization"]),
                ("Async Patterns", "How would you implement a retry mechanism with exponential backoff for failed API calls?", ["retry", "exponential backoff", "Promise", "async/await", "jitter", "max retries"]),
                ("Proxy", "How does the Proxy object work in JavaScript? Implement a validation proxy.", ["Proxy", "handler", "traps", "get", "set", "validation", "reactivity"]),
                ("Web Workers", "How would you offload CPU-intensive work to a Web Worker in JavaScript?", ["Web Worker", "postMessage", "transferable objects", "SharedArrayBuffer", "offscreen canvas"]),
                ("Service Workers", "How does a Service Worker enable offline functionality in a PWA?", ["Service Worker", "cache", "fetch event", "install", "activate", "offline first", "caching strategies"]),
                ("TypeScript", "How does TypeScript's type system differ from JavaScript? Explain generics and conditional types.", ["TypeScript", "static typing", "generics", "conditional types", "mapped types", "utility types"]),
            ],
            4: [
                ("Frontend Architecture", "Design a state management architecture for a large React application using Redux Toolkit.", ["Redux Toolkit", "slice", "createAsyncThunk", "RTK Query", "normalization", "selectors"]),
                ("System Design", "Design a real-time collaborative editing system using WebSockets and Operational Transform.", ["WebSocket", "Operational Transform", "CRDT", "conflict resolution", "real-time", "presence"]),
                ("Micro-frontends", "How would you implement a micro-frontend architecture using Module Federation?", ["Module Federation", "Webpack 5", "remoteEntry", "shared dependencies", "versioning", "independent deployment"]),
                ("Performance", "How would you optimize the bundle size and load time of a large React application?", ["code splitting", "lazy loading", "tree shaking", "bundle analyzer", "dynamic import", "prefetch"]),
                ("Testing", "Design a comprehensive testing strategy for a React application using Jest and React Testing Library.", ["Jest", "React Testing Library", "unit tests", "integration tests", "E2E tests", "Cypress", "MSW"]),
                ("CI/CD", "Design a CI/CD pipeline for a monorepo JavaScript project using GitHub Actions.", ["GitHub Actions", "monorepo", "caching", "matrix builds", "artifact upload", "deployment"]),
            ],
            5: [
                ("Advanced Architecture", "Design a plugin architecture for a JavaScript application supporting dynamic loading and unloading.", ["plugin system", "dynamic import", "module federation", "lifecycle hooks", "dependency injection", "sandboxing"]),
                ("Compiler Design", "How does the V8 JavaScript engine optimize hot code paths? Explain TurboFan and Ignition.", ["V8", "Ignition", "TurboFan", "JIT compilation", "deoptimization", "hidden classes", "inline caching"]),
                ("Distributed Systems", "Design a conflict-free replicated data type (CRDT) for a collaborative JavaScript application.", ["CRDT", "eventual consistency", "commutative", "associative", "idempotent", "state-based", "operation-based"]),
                ("Security", "Implement a Content Security Policy (CSP) and Subresource Integrity (SRI) for a JavaScript application.", ["CSP", "SRI", "nonce", "hash", "trusted types", "XSS prevention", "clickjacking"]),
                ("Performance", "How would you implement a custom virtual DOM diffing algorithm for a lightweight UI library?", ["virtual DOM", "diffing algorithm", "reconciliation", "key", "fiber", "work loop", "priority lanes"]),
                ("WebAssembly", "How would you integrate WebAssembly modules into a JavaScript application for performance-critical code?", ["WebAssembly", "wasm", "Emscripten", "Rust", "Go", "AssemblyScript", "memory", "imports/exports"]),
            ],
        },
        "TypeScript": {
            1: [
                ("TS Basics", "What is TypeScript and how does it differ from JavaScript?", ["TypeScript", "static typing", "compilation", "JavaScript superset", "type inference"]),
                ("Types", "What are the basic types in TypeScript?", ["primitive types", "any", "unknown", "never", "void", "null", "undefined", "tuple", "enum"]),
                ("Interfaces", "What is the difference between an interface and a type alias in TypeScript?", ["interface", "type alias", "declaration merging", "extends", "implements", "intersection", "union"]),
                ("Generics", "What are generics in TypeScript and how do you use them?", ["generics", "type parameters", "constraints", "default types", "generic functions", "generic classes"]),
                ("Union/Intersection", "What are union and intersection types in TypeScript?", ["union types", "intersection types", "discriminated unions", "type narrowing", "exhaustiveness checking"]),
                ("Type Guards", "What are type guards in TypeScript and how do you create custom type guards?", ["type guard", "typeof", "instanceof", "in operator", "user-defined type guards", "predicate"]),
                ("Utility Types", "Explain the common utility types in TypeScript: Partial, Required, Pick, Omit, Record.", ["Partial", "Required", "Pick", "Omit", "Record", "Exclude", "Extract", "NonNullable", "ReturnType"]),
                ("Configuration", "What are the important compiler options in tsconfig.json?", ["strict", "noImplicitAny", "strictNullChecks", "target", "module", "moduleResolution", "esModuleInterop"]),
            ],
            2: [
                ("Advanced Types", "What are conditional types in TypeScript? Explain the 'infer' keyword.", ["conditional types", "infer", "distributive conditional types", "type inference", "template literal types"]),
                ("Mapped Types", "What are mapped types in TypeScript? Explain keyof and in operators.", ["mapped types", "keyof", "in", "readonly", "optional", "template literal types", "mapped type modifiers"]),
                ("Declaration Merging", "How does declaration merging work in TypeScript?", ["declaration merging", "interface merging", "namespace merging", "module augmentation", "global augmentation"]),
                ("Module System", "How does TypeScript's module system work with ES Modules and CommonJS?", ["ES Modules", "CommonJS", "import/export", "require", "namespace", "triple-slash directives"]),
                ("Decorators", "How do decorators work in TypeScript? Explain the difference between experimental and standard decorators.", ["decorators", "experimental decorators", "standard decorators", "metadata", "reflect-metadata", "class decorators", "property decorators"]),
                ("Type Inference", "How does TypeScript's type inference work? Explain best practices for explicit vs implicit typing.", ["type inference", "contextual typing", "best common type", "control flow analysis", "narrowing"]),
            ],
            3: [
                ("Advanced Generics", "How do you implement a type-safe builder pattern using TypeScript generics?", ["builder pattern", "generics", "method chaining", "fluent API", "type safety", "phantom types"]),
                ("Template Literal Types", "How do template literal types work in TypeScript 4.1+? Provide practical examples.", ["template literal types", "string manipulation", "pattern matching", "recursive types", "inference"]),
                ("Recursive Types", "How do you define recursive types in TypeScript? Implement a type-safe JSON type.", ["recursive types", "JSON type", "self-referencing", "type aliases", "circular references"]),
                ("Type-Level Programming", "How do you implement a type-level factorial or fibonacci in TypeScript?", ["type-level computation", "recursive types", "conditional types", "tuple manipulation", "type operators"]),
                ("Module Federation", "How do you configure TypeScript for Module Federation in a micro-frontend architecture?", ["Module Federation", "Webpack 5", "shared dependencies", "type declarations", "remote types", "exposes"]),
                ("Performance", "How do you optimize TypeScript compilation speed for large projects?", ["incremental compilation", "project references", "skipLibCheck", "isolatedModules", "build mode", "watch mode"]),
            ],
            4: [
                ("Architecture", "Design a type-safe plugin system for a TypeScript application.", ["plugin system", "type-safe", "dependency injection", "interface segregation", "factory pattern", "module augmentation"]),
                ("API Design", "How do you design a type-safe REST API client using TypeScript and fetch?", ["type-safe API", "OpenAPI", "code generation", "type guards", "response validation", "Zod", "io-ts"]),
                ("State Management", "Design a type-safe state management solution for a React application using Zustand or Redux Toolkit.", ["Zustand", "Redux Toolkit", "type-safe", "selectors", "middleware", "devtools", "persistence"]),
                ("Testing", "How do you write type-safe tests for TypeScript code using Jest and Testing Library?", ["Jest", "Testing Library", "type-safe testing", "mock types", "spy types", "snapshot testing"]),
                ("Migration", "How do you migrate a large JavaScript codebase to TypeScript incrementally?", ["incremental migration", "allowJs", "checkJs", "strict mode", "type declarations", "definitelyTyped"]),
                ("Monorepo", "How do you configure TypeScript for a monorepo with shared packages?", ["monorepo", "project references", "composite", "declarationMap", "shared tsconfig", "path aliases"]),
            ],
            5: [
                ("Advanced Metaprogramming", "Implement a type-safe dependency injection container using TypeScript's type system.", ["dependency injection", "container", "inversion of control", "type-safe", "decorators", "reflect-metadata", "lifecycle"]),
                ("Compiler API", "How do you use the TypeScript Compiler API to build custom linting rules?", ["Compiler API", "AST", "SourceFile", "Transformer", "Diagnostic", "LanguageService", "Program"]),
                ("Advanced Patterns", "Implement a type-safe event emitter with discriminated union events in TypeScript.", ["event emitter", "discriminated unions", "type-safe", "listener", "once", "off", "strict event types"]),
                ("Library Design", "How do you design a TypeScript library with excellent developer experience and type safety?", ["library design", "public API", "internal types", "declaration files", "package exports", "side effects", "peer dependencies"]),
                ("Type System Limits", "What are the limitations of TypeScript's type system? When do you need runtime validation?", ["type system limits", "soundness", "unsoundness", "any", "type assertions", "runtime validation", "Zod", "io-ts"]),
                ("Future TS", "What are the upcoming features in TypeScript 5.x and beyond that will impact library authors?", ["TypeScript 5.x", "decorators", "const type parameters", "import attributes", "module detection", "isolatedDeclarations"]),
            ],
        },
        "SQL": {
            1: [
                ("SQL Basics", "What is the difference between INNER JOIN and LEFT JOIN in SQL?", ["INNER JOIN", "LEFT JOIN", "matching rows", "NULL values", "Venn diagram"]),
                ("Data Types", "What are the common numeric data types in SQL?", ["INTEGER", "BIGINT", "DECIMAL", "NUMERIC", "FLOAT", "REAL", "precision", "scale"]),
                ("Filtering", "What is the difference between WHERE and HAVING clauses?", ["WHERE", "HAVING", "row filtering", "group filtering", "aggregate functions"]),
                ("Aggregation", "What are the common aggregate functions in SQL?", ["COUNT", "SUM", "AVG", "MIN", "MAX", "GROUP BY", "DISTINCT"]),
                ("Subqueries", "What is a subquery in SQL and when would you use one?", ["subquery", "nested query", "correlated subquery", "EXISTS", "IN", "scalar subquery"]),
                ("Constraints", "What are the common constraints in SQL?", ["PRIMARY KEY", "FOREIGN KEY", "UNIQUE", "NOT NULL", "CHECK", "DEFAULT"]),
                ("Indexes", "What is an index in SQL and how does it improve query performance?", ["index", "B-tree", "clustered", "non-clustered", "covering index", "query optimizer"]),
                ("Transactions", "What is a transaction in SQL and what are ACID properties?", ["transaction", "ACID", "atomicity", "consistency", "isolation", "durability"]),
            ],
            2: [
                ("Joins", "Explain the difference between CROSS JOIN and FULL OUTER JOIN.", ["CROSS JOIN", "FULL OUTER JOIN", "Cartesian product", "matching rows", "NULL padding"]),
                ("Window Functions", "What are window functions in SQL? Explain ROW_NUMBER, RANK, and DENSE_RANK.", ["window functions", "OVER clause", "PARTITION BY", "ORDER BY", "ROW_NUMBER", "RANK", "DENSE_RANK", "LAG", "LEAD"]),
                ("CTEs", "What is a Common Table Expression (CTE) and when would you use it?", ["CTE", "WITH clause", "recursive CTE", "readability", "modularity", "recursion"]),
                ("Normalization", "Explain the first three normal forms (1NF, 2NF, 3NF) in database design.", ["1NF", "2NF", "3NF", "functional dependency", "partial dependency", "transitive dependency", "anomalies"]),
                ("Query Optimization", "How would you analyze and optimize a slow SQL query?", ["EXPLAIN", "execution plan", "index usage", "statistics", "query rewrite", "parameter sniffing"]),
                ("Locking", "What are the different isolation levels in SQL and how do they prevent concurrency issues?", ["READ UNCOMMITTED", "READ COMMITTED", "REPEATABLE READ", "SERIALIZABLE", "dirty read", "non-repeatable read", "phantom read"]),
            ],
            3: [
                ("Advanced Window Functions", "How do you use window functions to calculate running totals and moving averages?", ["window frame", "ROWS BETWEEN", "RANGE BETWEEN", "UNBOUNDED PRECEDING", "CURRENT ROW", "running total", "moving average"]),
                ("Recursive Queries", "How do you write a recursive CTE to traverse a hierarchical data structure?", ["recursive CTE", "anchor member", "recursive member", "hierarchy", "org chart", "bill of materials", "max recursion"]),
                ("Pivot/Unpivot", "How do you pivot and unpivot data in SQL?", ["PIVOT", "UNPIVOT", "CASE expression", "dynamic SQL", "column to row", "row to column"]),
                ("JSON Support", "How do you query and manipulate JSON data in PostgreSQL/MySQL?", ["JSON", "JSONB", "->", "->>", "jsonb_extract", "jsonb_set", "jsonb_array_elements", "indexing JSON"]),
                ("Full-Text Search", "How do you implement full-text search in PostgreSQL?", ["tsvector", "tsquery", "GIN index", "to_tsvector", "to_tsquery", "ranking", "highlighting"]),
                ("Partitioning", "How does table partitioning work in PostgreSQL? What are the benefits?", ["partitioning", "range partition", "list partition", "hash partition", "partition pruning", "maintenance", "performance"]),
            ],
            4: [
                ("Distributed SQL", "How does distributed SQL (e.g., CockroachDB, Spanner) achieve consistency and availability?", ["distributed SQL", "consensus", "Raft", "Paxos", "strong consistency", "horizontal scaling", "geo-distribution"]),
                ("NewSQL", "What is NewSQL and how does it differ from traditional SQL and NoSQL?", ["NewSQL", "horizontal scaling", "strong consistency", "distributed transactions", "Google Spanner", "CockroachDB", "YugabyteDB"]),
                ("Time-Series", "How would you design a database schema for time-series data in SQL?", ["time-series", "hypertables", "continuous aggregates", "compression", "retention policies", "TimescaleDB", "InfluxDB"]),
                ("Graph Queries", "How do you model and query graph data in SQL?", ["graph", "adjacency list", "nested sets", "closure table", "recursive CTE", "shortest path", "PageRank"]),
                ("Audit Logging", "How would you implement an audit logging system using SQL triggers?", ["triggers", "audit log", "FOR EACH ROW", "OLD/NEW", "transaction context", "immutable logs", "compliance"]),
                ("Multi-tenancy", "How would you implement multi-tenancy in a SQL database?", ["multi-tenancy", "shared schema", "separate schema", "separate database", "row-level security", "discriminator column", "RLS"]),
            ],
            5: [
                ("Advanced Optimization", "How would you optimize a complex SQL query with multiple joins and subqueries for a high-throughput system?", ["join order", "hash join", "merge join", "nested loop", "statistics", "histograms", "adaptive query processing", "plan forcing"]),
                ("Consistency Models", "Compare and contrast linearizability, sequential consistency, and eventual consistency in distributed databases.", ["linearizability", "sequential consistency", "eventual consistency", "causal consistency", "read your writes", "monotonic reads"]),
                ("Query Planning", "How does a query optimizer work? Explain cost-based optimization vs rule-based optimization.", ["query optimizer", "cost-based", "rule-based", "statistics", "cardinality estimation", "join enumeration", "memo structure", "Cascades framework"]),
                ("Storage Engines", "Compare and contrast the storage architectures of PostgreSQL, MySQL, and SQL Server.", ["storage engine", "B-tree", "LSM-tree", "heap", "clustered index", "MVCC", "WAL", "checkpoint", "vacuum"]),
                ("Distributed Transactions", "How do distributed transactions work in NewSQL databases? Compare 2PC, Paxos, and Raft.", ["distributed transactions", "2PC", "Paxos", "Raft", "consensus", "linearizability", "availability", "CAP theorem"]),
                ("Database Internals", "How does a database execute a query from parsing to result delivery?", ["parser", "analyzer", "optimizer", "planner", "executor", "storage engine", "buffer pool", "lock manager", "log manager"]),
            ],
        },
        "Spring Boot": {
            1: [
                ("Spring Boot Basics", "What is Spring Boot and how does it differ from the Spring Framework?", ["Spring Boot", "auto-configuration", "starter dependencies", "embedded server", "Spring Framework"]),
                ("Auto-configuration", "How does Spring Boot's auto-configuration work?", ["@EnableAutoConfiguration", "spring.factories", "conditional annotations", "starter POMs"]),
                ("Application Properties", "How do you configure a Spring Boot application using application.properties or application.yml?", ["application.properties", "application.yml", "profile-specific", "environment variables", "command line args"]),
                ("Dependency Injection", "Explain the difference between @Autowired, @Inject, and @Resource in Spring.", ["@Autowired", "@Inject", "@Resource", "qualifier", "primary", "constructor injection"]),
                ("REST Controllers", "How do you create a REST API in Spring Boot?", ["@RestController", "@RequestMapping", "@GetMapping", "@PostMapping", "RequestBody", "ResponseEntity"]),
                ("Data Access", "How do you configure a data source in Spring Boot?", ["DataSource", "JdbcTemplate", "HikariCP", "connection pool", "application.properties"]),
                ("Testing", "How do you write unit tests for a Spring Boot application?", ["@SpringBootTest", "@MockBean", "MockMvc", "TestRestTemplate", "JUnit 5", "AssertJ"]),
                ("Actuator", "What is Spring Boot Actuator and what endpoints does it provide?", ["Actuator", "health", "metrics", "info", "env", "beans", "mappings", "security"]),
            ],
            2: [
                ("Spring Data JPA", "How does Spring Data JPA simplify data access?", ["JpaRepository", "query methods", "@Query", "pagination", "sorting", "specifications", "auditing"]),
                ("Transaction Management", "How does @Transactional work in Spring? Explain propagation and isolation.", ["@Transactional", "propagation", "isolation", "rollback", "read-only", "timeout"]),
                ("Security", "How do you secure a Spring Boot application with Spring Security?", ["Spring Security", "filter chain", "authentication", "authorization", "JWT", "OAuth2", "method security"]),
                ("Caching", "How do you implement caching in Spring Boot?", ["@Cacheable", "@CachePut", "@CacheEvict", "CacheManager", "Redis", "Caffeine", "cache abstraction"]),
                ("Async Processing", "How do you implement asynchronous processing in Spring Boot?", ["@Async", "CompletableFuture", "Executor", "thread pool", "task executor", "scheduler"]),
                ("Validation", "How do you implement validation in Spring Boot?", ["@Valid", "@Validated", "Bean Validation", "Hibernate Validator", "custom constraints", "method validation"]),
            ],
            3: [
                ("Microservices", "How do you build microservices with Spring Boot and Spring Cloud?", ["Spring Cloud", "service discovery", "config server", "API gateway", "circuit breaker", "distributed tracing"]),
                ("Event-Driven", "How do you implement event-driven architecture in Spring Boot?", ["ApplicationEvent", "EventListener", "@EventListener", "ApplicationEventPublisher", "Spring Cloud Stream", "Kafka"]),
                ("Database Migration", "How do you manage database migrations in Spring Boot?", ["Flyway", "Liquibase", "versioned migrations", "repeatable migrations", "callbacks", "baseline"]),
                ("Reactive", "How do you build reactive applications with Spring WebFlux?", ["WebFlux", "Mono", "Flux", "reactive streams", "backpressure", "RouterFunction", "HandlerFunction"]),
                ("Observability", "How do you implement observability in Spring Boot applications?", ["Micrometer", "Prometheus", "Grafana", "distributed tracing", "OpenTelemetry", "Zipkin", "logs", "metrics", "traces"]),
                ("Performance", "How do you optimize the startup time and memory usage of a Spring Boot application?", ["GraalVM", "native image", "AOT compilation", "lazy initialization", "class data sharing", "jlink", "module system"]),
            ],
            4: [
                ("Architecture", "Design a resilient microservices architecture using Spring Cloud.", ["circuit breaker", "retry", "timeout", "bulkhead", "fallback", "Resilience4j", "Sentinel", "service mesh"]),
                ("Event Streaming", "How do you implement event sourcing with Spring Boot and Kafka?", ["event sourcing", "CQRS", "event store", "Kafka", "Spring Cloud Stream", "aggregate", "event handler", "snapshot"]),
                ("Security Architecture", "Design a zero-trust security architecture for Spring Boot microservices.", ["zero-trust", "mTLS", "SPIFFE", "SPIRE", "service mesh", "Istio", "certificate rotation", "identity"]),
                ("Performance", "How would you optimize a Spring Boot application for high throughput and low latency?", ["connection pooling", "thread pools", "async processing", "caching", "profiling", "JFR", "GC tuning", "JIT compilation"]),
                ("Database Sharding", "How would you implement database sharding in a Spring Boot application?", ["sharding", "sharding key", "ShardingSphere", "read/write splitting", "distributed transactions", "consistent hashing"]),
                ("Cloud Native", "How do you deploy Spring Boot applications to Kubernetes?", ["Docker", "Kubernetes", "Helm", "Kustomize", "ConfigMap", "Secret", "Ingress", "service", "deployment", "HPA"]),
            ],
            5: [
                ("Advanced Patterns", "Implement the Saga pattern for distributed transactions in Spring Boot.", ["Saga", "choreography", "orchestration", "compensating transactions", "event-driven", "state machine", "idempotency"]),
                ("Advanced Reactive", "How do you handle backpressure in Spring WebFlux?", ["backpressure", "onBackpressureBuffer", "onBackpressureDrop", "onBackpressureLatest", "reactive streams", "request(n)"]),
                ("Advanced Security", "Implement OAuth2 resource server with JWT validation in Spring Boot.", ["OAuth2", "JWT", "JWK Set", "token validation", "scopes", "authorities", "introspection", "revocation"]),
                ("Advanced Observability", "Implement custom metrics and distributed tracing for a Spring Boot application.", ["Micrometer", "MeterRegistry", "Timer", "Counter", "Gauge", "DistributionSummary", "OpenTelemetry", "Span", "TraceContext"]),
                ("Advanced Performance", "How would you implement a custom JVM agent for profiling a Spring Boot application?", ["JVM agent", "JVMTI", "Byte Buddy", "instrumentation", "class redefinition", "method entry/exit", "allocation tracking"]),
                ("Chaos Engineering", "How would you implement chaos engineering for a Spring Boot microservices platform?", ["chaos engineering", "failure injection", "latency injection", "fault injection", "Litmus", "Chaos Mesh", "steady state", "hypothesis", "blast radius"]),
            ],
        },
        "React": {
            1: [
                ("React Basics", "What is React and how does it differ from other frontend frameworks?", ["React", "virtual DOM", "components", "JSX", "declarative", "component-based"]),
                ("Components", "What is the difference between functional and class components in React?", ["functional component", "class component", "hooks", "lifecycle methods", "this binding"]),
                ("JSX", "What is JSX and how does it work?", ["JSX", "syntax extension", "babel", "React.createElement", "expression interpolation"]),
                ("Props", "What are props in React and how do you pass data between components?", ["props", "prop drilling", "defaultProps", "propTypes", "children", "destructuring"]),
                ("State", "What is the difference between useState and useReducer hooks?", ["useState", "useReducer", "state management", "complex state", "dispatch", "lazy initialization"]),
                ("Effects", "What is the useEffect hook and how does it handle side effects?", ["useEffect", "side effects", "cleanup function", "dependency array", "mount", "unmount", "update"]),
                ("Lists", "How do you render lists in React and why are keys important?", ["map", "keys", "reconciliation", "identity", "performance", "index as key anti-pattern"]),
                ("Events", "How do you handle events in React?", ["synthetic events", "event pooling", "onClick", "onChange", "preventDefault", "stopPropagation", "event handlers"]),
            ],
            2: [
                ("Hooks", "What are the rules of hooks in React?", ["rules of hooks", "top level", "no loops", "no conditions", "no nested functions", "custom hooks"]),
                ("Context", "How does React Context API work and when should you use it?", ["Context", "Provider", "useContext", "prop drilling", "global state", "re-renders", "memoization"]),
                ("Refs", "What is useRef and how does it differ from useState?", ["useRef", "mutable ref", "DOM access", "persistent value", "no re-render", "current property"]),
                ("Performance", "How do you optimize React component performance?", ["React.memo", "useMemo", "useCallback", "useTransition", "useDeferredValue", "profiling", "why-did-you-render"]),
                ("Forms", "How do you handle forms in React? Compare controlled vs uncontrolled components.", ["controlled", "uncontrolled", "onChange", "onSubmit", "validation", "React Hook Form", "Formik"]),
                ("Testing", "How do you test React components using React Testing Library?", ["RTL", "render", "screen", "fireEvent", "userEvent", "queries", "async", "jest"]),
            ],
            3: [
                ("Advanced Hooks", "How would you implement a custom hook for data fetching with caching and deduplication?", ["custom hook", "useEffect", "useState", "useRef", "AbortController", "cache", "deduplication", "stale-while-revalidate"]),
                ("State Management", "How would you implement global state management using Zustand?", ["Zustand", "create", "selector", "middleware", "persistence", "devtools", "transient updates"]),
                ("Server State", "How does React Query (TanStack Query) manage server state?", ["React Query", "useQuery", "useMutation", "queryClient", "caching", "invalidations", "optimistic updates", "pagination"]),
                ("Routing", "How does React Router v6 handle routing and data loading?", ["React Router", "createBrowserRouter", "loader", "action", "Outlet", "nested routes", "lazy loading", "errorElement"]),
                ("Suspense", "How does React Suspense work for code splitting and data fetching?", ["Suspense", "lazy", "Suspense boundary", "fallback", "useTransition", "useDeferredValue", "startTransition"]),
                ("Server Components", "What are React Server Components and how do they differ from client components?", ["RSC", "server components", "client components", "use client", "use server", "streaming", "hydration", "Next.js"]),
            ],
            4: [
                ("Architecture", "Design a scalable React application architecture for a large team.", ["monorepo", "feature folders", "shared components", "design system", "storybook", "module federation", "code ownership"]),
                ("Performance", "How would you optimize a React application for Core Web Vitals?", ["LCP", "FID", "CLS", "lazy loading", "image optimization", "font optimization", "critical CSS", "preloading"]),
                ("Accessibility", "How do you ensure React applications are accessible?", ["WCAG", "ARIA", "semantic HTML", "focus management", "keyboard navigation", "screen readers", "color contrast", "eslint-plugin-jsx-a11y"]),
                ("Internationalization", "How do you implement internationalization (i18n) in a React application?", ["i18n", "react-i18next", "translation files", "language detection", "interpolation", "pluralization", "RTL"]),
                ("Micro-frontends", "How would you implement a micro-frontend architecture using Module Federation?", ["Module Federation", "Webpack 5", "remoteEntry", "shared dependencies", "versioning", "independent deployment", "runtime integration"]),
                ("Design Systems", "How do you build and maintain a design system in React?", ["design system", "Storybook", "component library", "tokens", "theming", "versioning", "documentation", "testing", "CI/CD"]),
            ],
            5: [
                ("Advanced Architecture", "Design a plugin architecture for a React application supporting dynamic loading and unloading.", ["plugin system", "dynamic import", "module federation", "lifecycle hooks", "dependency injection", "sandboxing"]),
                ("Compiler", "How does the React compiler (React Forget) optimize components automatically?", ["React Forget", "compiler", "auto-memoization", "useMemo", "useCallback", "compiler optimization", "invalidation"]),
                ("Concurrent Features", "How do concurrent features in React 18 improve user experience?", ["concurrent rendering", "useTransition", "useDeferredValue", "Suspense", "startTransition", "useId", "useSyncExternalStore"]),
                ("Advanced Patterns", "Implement a headless UI component library with compound components and render props.", ["compound components", "render props", "headless UI", "state reducers", "controlled/uncontrolled", "TypeScript", "accessibility"]),
                ("Advanced Testing", "How do you implement visual regression testing for a React component library?", ["visual regression", "Chromatic", "Storybook", "Percy", "Playwright", "snapshot testing", "baseline", "diff"]),
                ("Future React", "What are the upcoming features in React 19 and beyond that will impact application architecture?", ["React 19", "use", "useOptimistic", "useActionState", "form actions", "server components", "asset loading", "metadata"]),
            ],
        },
    }

    # Generate the JSON structure
    result = {"questions": []}
    
    question_id_counter = 1
    
    for skill, difficulties in skills_data.items():
        for difficulty, topics in difficulties.items():
            for i, (topic, question_text, expected_concepts) in enumerate(topics):
                # Generate question_id in format SKILL_L{D}_{NNN}
                skill_short = skill.replace(" ", "").replace("+", "").replace("#", "Sharp")
                question_id = f"{skill_short.upper()}_L{difficulty}_{str(question_id_counter).zfill(3)}"
                question_id_counter += 1
                
                # Determine question type based on difficulty
                if difficulty == 1:
                    question_type = "Conceptual"
                    rubric = {"technical_accuracy": 50, "conceptual_understanding": 50}
                elif difficulty == 2:
                    question_type = "Scenario-Based"
                    rubric = {"technical_accuracy": 40, "practical_reasoning": 30, "conceptual_understanding": 30}
                elif difficulty == 3:
                    question_type = "Implementation"
                    rubric = {"technical_accuracy": 40, "implementation_details": 30, "conceptual_understanding": 30}
                elif difficulty == 4:
                    question_type = "Architecture"
                    rubric = {"technical_accuracy": 30, "architectural_reasoning": 40, "tradeoff_analysis": 30}
                else:  # difficulty == 5
                    question_type = "Advanced Depth"
                    rubric = {"technical_accuracy": 30, "deep_reasoning": 40, "tradeoff_analysis": 30}
                
                question = {
                    "question_id": question_id,
                    "skill": skill,
                    "topic": topic,
                    "difficulty_level": difficulty,
                    "question_type": question_type,
                    "question": question_text,
                    "expected_concepts": expected_concepts,
                    "evaluation_rubric": rubric,
                    "is_active": True,
                    "source": "seed",
                    "author": "IntervAI Team"
                }
                result["questions"].append(question)
    
    return result

if __name__ == "__main__":
    data = generate_questions()
    print(f"Generated {len(data['questions'])} questions")
    
    # Count by skill and difficulty
    from collections import Counter
    skill_counts = Counter()
    skill_diff_counts = Counter()
    for q in data["questions"]:
        skill_counts[q["skill"]] += 1
        skill_diff_counts[(q["skill"], q["difficulty_level"])] += 1
    
    print("\nQuestions per skill:")
    for skill, count in sorted(skill_counts.items()):
        print(f"  {skill}: {count}")
    
    print("\nQuestions per skill per difficulty:")
    for (skill, diff), count in sorted(skill_diff_counts.items()):
        print(f"  {skill} L{diff}: {count}")
    
    # Save to file
    with open("backend/app/resources/question_bank_seed.json", "w") as f:
        json.dump(data, f, indent=2)
    print("\nSaved to backend/app/resources/question_bank_seed.json")