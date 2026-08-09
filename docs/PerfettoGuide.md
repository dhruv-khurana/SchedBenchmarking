# Step 1: Start the Perfetto Services (Remote Machine)

On macmini02 server, open two separate terminals.

Terminal 1

Start the Perfetto tracing service:

```sh
sudo /usr/sbin/traced
```

Leave this terminal running.

Terminal 2

Start the Perfetto probe service:

```sh
sudo /usr/sbin/traced_probes
```

Leave this terminal running as well.

# Step 2: Create an SSH Port Forward (Local Machine)

On your local machine, create an SSH tunnel that forwards the Perfetto port:

```sh
ssh -v -N -L 9001:127.0.0.1:9001 sip@macmini02
```

Keep this terminal open while tracing.

This forwards your local port 9001 to port 9001 on macmini02, allowing the benchmarking script to communicate with the Perfetto service.

# Step 3: Run the Benchmark

Execute the benchmarking script with Perfetto tracing enabled:

```sh
python3 -m schedbench.main -s <scheduler> -S <benchmark_suite> -b <benchmark> -t <trials> --timeout <seconds> --perfetto --perfetto-host macmini02 --perfetto-port 9001 --perfetto-forward-port 9001
```

Example:

```sh
python3 -m schedbench.main -s EEVDF -S stress_ng -b cpu -t 1 --timeout 5 --perfetto --perfetto-host macmini02 --perfetto-port 9001 --perfetto-forward-port 9001
```

Traces land in `results/traces/` as `<scheduler>_<suite>_<benchmark>.pftrace`.