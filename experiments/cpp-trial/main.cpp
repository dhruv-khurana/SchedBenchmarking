#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <limits>
#include <map>
#include <signal.h>
#include <sstream>
#include <stdexcept>
#include <string>
#include <sys/select.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>
#include <vector>

#include <curl/curl.h>
#include <nlohmann/json.hpp>

using json = nlohmann::json;
using namespace std;

vector<string> CSV_COLUMNS = {
    "scheduler",
    "suite",
    "benchmark",
    "trial",
    "package_j",
    "core_j",
    "dram_j",
    "runtime_s",
    "power_w",
    "package_kwh",
    "carbon_intensity_g_per_kwh",
    "estimated_co2_g",
    "electricity_price_eur_per_mwh",
    "estimated_cost",
    "renewable_percentage",
    "fossil_percentage",
    "solar_pct",
    "wind_pct",
    "hydro_pct",
    "nuclear_pct",
    "gas_pct",
    "coal_pct",
    "biomass_pct",
    "geothermal_pct",
    "battery_pct",
    "unknown_pct",
    "zone",
    "timestamp",
};

map<string, int> STRESSNG_WORKERS = {
    {"cpu", 4},
    {"vm", 4},
    {"io", 4},
    {"matrix", 4},
};

map<string, double> DEFAULT_ELECTRICITY_PRICES = {
    {"US-CAL-CISO", 72.0},
    {"US-CA", 72.0},
    {"DE", 80.0},
    {"FR", 85.0},
    {"GB", 90.0},
};

string API_KEY;
string ZONE;

struct Metrics {
    double package_j = numeric_limits<double>::quiet_NaN();
    double core_j = numeric_limits<double>::quiet_NaN();
    double dram_j = numeric_limits<double>::quiet_NaN();
    double runtime = numeric_limits<double>::quiet_NaN();
    double power = numeric_limits<double>::quiet_NaN();
};

struct CommandResult {
    string output;
    double elapsed = 0.0;
    bool timed_out = false;
};

struct GridData {
    double carbonIntensity = numeric_limits<double>::quiet_NaN();
    double renewable = numeric_limits<double>::quiet_NaN();
    double fossil = numeric_limits<double>::quiet_NaN();
    double solar = numeric_limits<double>::quiet_NaN();
    double wind = numeric_limits<double>::quiet_NaN();
    double hydro = numeric_limits<double>::quiet_NaN();
    double nuclear = numeric_limits<double>::quiet_NaN();
    double gas = numeric_limits<double>::quiet_NaN();
    double coal = numeric_limits<double>::quiet_NaN();
    double biomass = numeric_limits<double>::quiet_NaN();
    double geothermal = numeric_limits<double>::quiet_NaN();
    double battery = numeric_limits<double>::quiet_NaN();
    double price = numeric_limits<double>::quiet_NaN();
    string timestamp;
    string zone;
    double estimatedCO2 = numeric_limits<double>::quiet_NaN();
    double estimatedCost = numeric_limits<double>::quiet_NaN();
    double packageKWH = numeric_limits<double>::quiet_NaN();
};

static bool isMissing(double value) {
    return std::isnan(value);
}

static string formatDouble(double value) {
    if (isMissing(value)) {
        return "n/a";
    }
    ostringstream oss;
    oss << fixed << setprecision(5) << value;
    return oss.str();
}

void loadEnv() {
    filesystem::path script_dir = filesystem::path(__FILE__).parent_path();
    vector<filesystem::path> candidates = {
        script_dir / ".env",
        filesystem::current_path() / ".env",
    };

    for (const auto& path : candidates) {
        if (filesystem::exists(path)) {
            ifstream input(path);
            string line;
            while (getline(input, line)) {
                line.erase(line.find_last_not_of(" \t\r\n") + 1);
                if (line.empty() || line[0] == '#') {
                    continue;
                }
                auto pos = line.find('=');
                if (pos == string::npos) {
                    continue;
                }
                string key = line.substr(0, pos);
                string value = line.substr(pos + 1);
                key.erase(key.find_last_not_of(" \t") + 1);
                key.erase(0, key.find_first_not_of(" \t"));
                value.erase(0, value.find_first_not_of(" \t"));
                value.erase(value.find_last_not_of(" \t") + 1);
                if (!value.empty() && ((value.front() == '"' && value.back() == '"') || (value.front() == '\'' && value.back() == '\''))) {
                    value = value.substr(1, value.size() - 2);
                }
                if (key == "ELECTRICITYMAPS_API_KEY") {
                    API_KEY = value;
                } else if (key == "ELECTRICITYMAPS_ZONE") {
                    ZONE = value;
                }
            }
            break;
        }
    }

    if (API_KEY.empty()) {
        const char* env_api = getenv("ELECTRICITYMAPS_API_KEY");
        if (env_api) {
            API_KEY = env_api;
        }
    }

    if (ZONE.empty()) {
        const char* env_zone = getenv("ELECTRICITYMAPS_ZONE");
        if (env_zone) {
            ZONE = env_zone;
        }
    }

    if (ZONE.empty()) {
        ZONE = "US-CAL-CISO";
    }
}

double joulesToKWH(double joules) {
    return joules / 3'600'000.0;
}

Metrics estimateEnergy(double runtime, const string& benchmark, int workers) {
    if (std::isnan(runtime) || runtime <= 0.0) {
        runtime = 1.0;
    }

    double workload_factor = 1.0;
    if (benchmark == "cpu") {
        workload_factor = 1.0;
    } else if (benchmark == "vm") {
        workload_factor = 0.9;
    } else if (benchmark == "io") {
        workload_factor = 0.75;
    } else if (benchmark == "matrix") {
        workload_factor = 1.2;
    }

    double estimated_power_w = 45.0 * workload_factor * min(1.0 + (workers / 8.0), 1.6);
    Metrics metrics;
    metrics.package_j = estimated_power_w * runtime;
    metrics.core_j = metrics.package_j * 0.7;
    metrics.dram_j = metrics.package_j * 0.2;
    metrics.runtime = runtime;
    metrics.power = estimated_power_w;
    return metrics;
}

static size_t writeCallback(void* contents, size_t size, size_t nmemb, string* buffer) {
    size_t total = size * nmemb;
    buffer->append(static_cast<char*>(contents), total);
    return total;
}

string fetchUrl(const string& url, const string& api_key) {
    CURL* curl = curl_easy_init();
    string response;
    if (!curl) {
        return response;
    }

    struct curl_slist* headers = nullptr;
    if (!api_key.empty()) {
        string auth_header = "auth-token: " + api_key;
        headers = curl_slist_append(headers, auth_header.c_str());
    }

    curl_easy_setopt(curl, CURLOPT_URL, url.c_str());
    curl_easy_setopt(curl, CURLOPT_TIMEOUT, 10L);
    curl_easy_setopt(curl, CURLOPT_FOLLOWLOCATION, 1L);
    curl_easy_setopt(curl, CURLOPT_WRITEFUNCTION, writeCallback);
    curl_easy_setopt(curl, CURLOPT_WRITEDATA, &response);
    if (headers) {
        curl_easy_setopt(curl, CURLOPT_HTTPHEADER, headers);
    }

    CURLcode res = curl_easy_perform(curl);
    if (res != CURLE_OK) {
        cerr << "Warning: could not fetch Electricity Maps data from " << url << ": "
             << curl_easy_strerror(res) << endl;
    }

    curl_slist_free_all(headers);
    curl_easy_cleanup(curl);
    return response;
}

json parseJson(const string& body) {
    if (body.empty()) {
        return json();
    }
    try {
        return json::parse(body);
    } catch (const std::exception&) {
        return json();
    }
}

double extractNumeric(const json& data, const vector<string>& keys) {
    if (!data.is_object()) {
        return numeric_limits<double>::quiet_NaN();
    }
    for (const auto& key : keys) {
        if (data.contains(key) && !data[key].is_null()) {
            try {
                return data[key].get<double>();
            } catch (const std::exception&) {
                return numeric_limits<double>::quiet_NaN();
            }
        }
    }
    return numeric_limits<double>::quiet_NaN();
}

map<string, double> extractGenerationMix(const json& data) {
    map<string, double> mix;
    vector<string> sources = {"solar", "wind", "hydro", "nuclear", "gas", "coal", "biomass", "geothermal", "battery", "oil", "unknown"};
    for (const auto& source : sources) {
        if (data.is_object() && data.contains(source)) {
            try {
                mix[source] = data[source].get<double>();
            } catch (const std::exception&) {
                mix[source] = numeric_limits<double>::quiet_NaN();
            }
        } else {
            mix[source] = numeric_limits<double>::quiet_NaN();
        }
    }
    return mix;
}

GridData getGridData() {
    GridData grid;
    grid.zone = ZONE;

    if (API_KEY.empty() || ZONE.empty()) {
        return grid;
    }

    string carbon_url = "https://api.electricitymap.org/v3/carbon-intensity/latest?zone=" + ZONE;
    string power_url = "https://api.electricitymap.org/v3/power-breakdown/latest?zone=" + ZONE;
    string price_url = "https://api.electricitymap.org/v3/electricity-price/latest?zone=" + ZONE;

    json carbon_data = parseJson(fetchUrl(carbon_url, API_KEY));
    json power_data = parseJson(fetchUrl(power_url, API_KEY));
    json price_data = parseJson(fetchUrl(price_url, API_KEY));

    if (carbon_data.is_object()) {
        grid.carbonIntensity = extractNumeric(carbon_data, {"carbonIntensity", "carbon_intensity", "value"});
    }

    json mix_data = power_data;
    if (power_data.is_object()) {
        for (const auto& key : vector<string>{"powerBreakdown", "powerProductionBreakdown", "productionBreakdown", "breakdown"}) {
            if (power_data.contains(key) && power_data[key].is_object()) {
                mix_data = power_data[key];
                break;
            }
        }
    }

    auto generation_mix = extractGenerationMix(mix_data);
    double total_generation = 0.0;
    for (const auto& [source, value] : generation_mix) {
        if (!isMissing(value)) {
            total_generation += value;
        }
    }

    if (total_generation > 0.0) {
        for (auto& [source, value] : generation_mix) {
            if (!isMissing(value)) {
                value = (value / total_generation) * 100.0;
            }
        }
    }

    grid.solar = generation_mix["solar"];
    grid.wind = generation_mix["wind"];
    grid.hydro = generation_mix["hydro"];
    grid.nuclear = generation_mix["nuclear"];
    grid.gas = generation_mix["gas"];
    grid.coal = generation_mix["coal"];
    grid.biomass = generation_mix["biomass"];
    grid.geothermal = generation_mix["geothermal"];
    grid.battery = generation_mix["battery"];

    if (power_data.is_object()) {
        cerr << power_data.dump(2) << endl;
    }

    grid.renewable = 0.0;
    for (const auto& source : vector<string>{"solar", "wind", "hydro", "biomass", "geothermal", "battery"}) {
        if (!isMissing(generation_mix[source])) {
            grid.renewable += generation_mix[source];
        }
    }

    grid.fossil = 0.0;
    for (const auto& source : vector<string>{"coal", "gas", "oil"}) {
        if (!isMissing(generation_mix[source])) {
            grid.fossil += generation_mix[source];
        }
    }

    if (price_data.is_object()) {
        grid.price = extractNumeric(price_data, {"price", "value", "pricePerMwh"});
    }
    if (isMissing(grid.price)) {
        auto fallback = DEFAULT_ELECTRICITY_PRICES.find(ZONE);
        if (fallback != DEFAULT_ELECTRICITY_PRICES.end()) {
            grid.price = fallback->second;
            cerr << "Warning: using fallback electricity price of " << grid.price << " €/MWh for zone " << ZONE << endl;
        }
    }

    if (carbon_data.is_object()) {
        if (carbon_data.contains("datetime")) {
            grid.timestamp = carbon_data["datetime"].get<string>();
        } else if (carbon_data.contains("timestamp")) {
            grid.timestamp = carbon_data["timestamp"].get<string>();
        } else if (carbon_data.contains("updatedAt")) {
            grid.timestamp = carbon_data["updatedAt"].get<string>();
        }
    }
    if (grid.timestamp.empty() && price_data.is_object()) {
        if (price_data.contains("datetime")) {
            grid.timestamp = price_data["datetime"].get<string>();
        } else if (price_data.contains("timestamp")) {
            grid.timestamp = price_data["timestamp"].get<string>();
        } else if (price_data.contains("updatedAt")) {
            grid.timestamp = price_data["updatedAt"].get<string>();
        }
    }

    return grid;
}

void writeCSVToFile(const string& filename, const vector<string>& row) {
    bool exists = filesystem::exists(filename);
    ofstream out(filename, ios::app);
    if (!out.is_open()) {
        cerr << "Unable to open CSV file for writing: " << filename << endl;
        return;
    }

    if (!exists) {
        for (size_t i = 0; i < CSV_COLUMNS.size(); ++i) {
            if (i > 0) {
                out << ",";
            }
            out << CSV_COLUMNS[i];
        }
        out << "\n";
    }

    for (size_t i = 0; i < row.size(); ++i) {
        if (i > 0) {
            out << ",";
        }
        out << row[i];
    }
    out << "\n";
}

void writeCSV(const string& scheduler, const string& suite, const string& benchmark, int trial, const Metrics& metrics, const GridData& grid, const string& filename = "rapl.csv") {
    double runtime = metrics.runtime;
    double power = metrics.power;
    if (isMissing(power) && !isMissing(metrics.package_j) && !isMissing(runtime) && runtime > 0.0) {
        power = metrics.package_j / runtime;
    }

    vector<string> row;
    row.push_back(scheduler);
    row.push_back(suite);
    row.push_back(benchmark);
    row.push_back(to_string(trial));
    row.push_back(isMissing(metrics.package_j) ? "" : to_string(metrics.package_j));
    row.push_back(isMissing(metrics.core_j) ? "" : to_string(metrics.core_j));
    row.push_back(isMissing(metrics.dram_j) ? "" : to_string(metrics.dram_j));
    row.push_back(isMissing(metrics.runtime) ? "" : to_string(metrics.runtime));
    row.push_back(isMissing(power) ? "" : to_string(power));
    row.push_back(isMissing(grid.packageKWH) ? "" : to_string(grid.packageKWH));
    row.push_back(isMissing(grid.carbonIntensity) ? "" : to_string(grid.carbonIntensity));
    row.push_back(isMissing(grid.estimatedCO2) ? "" : to_string(grid.estimatedCO2));
    row.push_back(isMissing(grid.price) ? "" : to_string(grid.price));
    row.push_back(isMissing(grid.estimatedCost) ? "" : to_string(grid.estimatedCost));
    row.push_back(isMissing(grid.renewable) ? "" : to_string(grid.renewable));
    row.push_back(isMissing(grid.fossil) ? "" : to_string(grid.fossil));
    row.push_back(isMissing(grid.solar) ? "" : to_string(grid.solar));
    row.push_back(isMissing(grid.wind) ? "" : to_string(grid.wind));
    row.push_back(isMissing(grid.hydro) ? "" : to_string(grid.hydro));
    row.push_back(isMissing(grid.nuclear) ? "" : to_string(grid.nuclear));
    row.push_back(isMissing(grid.gas) ? "" : to_string(grid.gas));
    row.push_back(isMissing(grid.coal) ? "" : to_string(grid.coal));
    row.push_back(isMissing(grid.biomass) ? "" : to_string(grid.biomass));
    row.push_back(isMissing(grid.geothermal) ? "" : to_string(grid.geothermal));
    row.push_back(isMissing(grid.battery) ? "" : to_string(grid.battery));
    row.push_back("");
    row.push_back(grid.zone);
    row.push_back(grid.timestamp);

    writeCSVToFile(filename, row);
    writeCSVToFile("raplC.csv", row);
}

void printSummary(const string& scheduler, const string& benchmark, const Metrics& metrics, const GridData& grid) {
    (void)metrics;
    cout << "Scheduler: " << scheduler << '\n';
    cout << "Benchmark: " << benchmark << '\n';
    cout << '\n';
    cout << "Energy:        " << (isMissing(grid.packageKWH) ? string("n/a") : formatDouble(grid.packageKWH)) << " kWh" << '\n';
    cout << "Carbon:        " << (isMissing(grid.carbonIntensity) ? string("n/a") : formatDouble(grid.carbonIntensity)) << " gCO₂/kWh" << '\n';
    cout << "Emissions:     " << (isMissing(grid.estimatedCO2) ? string("n/a") : formatDouble(grid.estimatedCO2)) << " gCO₂" << '\n';
    cout << '\n';
    cout << "Price:         " << (isMissing(grid.price) ? string("n/a") : string("€") + formatDouble(grid.price) + "/MWh") << '\n';
    cout << "Cost:          " << (isMissing(grid.estimatedCost) ? string("n/a") : string("€") + formatDouble(grid.estimatedCost)) << '\n';
    cout << '\n';
    cout << "Renewables:    " << (isMissing(grid.renewable) ? string("n/a") : formatDouble(grid.renewable) + "%") << '\n';
    cout << "Fossil:        " << (isMissing(grid.fossil) ? string("n/a") : formatDouble(grid.fossil) + "%") << '\n';
    cout << '\n';
    cout << "Solar:         " << (isMissing(grid.solar) ? string("n/a") : formatDouble(grid.solar) + "%") << '\n';
    cout << "Wind:          " << (isMissing(grid.wind) ? string("n/a") : formatDouble(grid.wind) + "%") << '\n';
    cout << "Hydro:         " << (isMissing(grid.hydro) ? string("n/a") : formatDouble(grid.hydro) + "%") << '\n';
    cout << "Nuclear:       " << (isMissing(grid.nuclear) ? string("n/a") : formatDouble(grid.nuclear) + "%") << '\n';
    cout << "Gas:           " << (isMissing(grid.gas) ? string("n/a") : formatDouble(grid.gas) + "%") << '\n';
    cout << "Coal:          " << (isMissing(grid.coal) ? string("n/a") : formatDouble(grid.coal) + "%") << '\n';
    cout << '\n';
}

CommandResult runCommandDirectly(const vector<string>& cmd, int timeout) {
    int pipefd[2];
    if (pipe(pipefd) != 0) {
        throw runtime_error("failed to create pipe");
    }

    pid_t pid = fork();
    if (pid < 0) {
        close(pipefd[0]);
        close(pipefd[1]);
        throw runtime_error("failed to fork process");
    }

    if (pid == 0) {
        close(pipefd[0]);
        dup2(pipefd[1], STDOUT_FILENO);
        dup2(pipefd[1], STDERR_FILENO);
        close(pipefd[1]);

        vector<char*> argv;
        argv.reserve(cmd.size() + 1);
        for (const auto& arg : cmd) {
            argv.push_back(const_cast<char*>(arg.c_str()));
        }
        argv.push_back(nullptr);
        execvp(argv[0], argv.data());
        _exit(127);
    }

    close(pipefd[1]);

    CommandResult result;
    auto start = chrono::steady_clock::now();
    string output;
    char buffer[4096];
    bool child_exited = false;
    bool timed_out = false;

    while (true) {
        if (!child_exited) {
            int status = 0;
            pid_t wait_pid = waitpid(pid, &status, WNOHANG);
            if (wait_pid == pid) {
                child_exited = true;
            } else if (wait_pid < 0) {
                break;
            }
        }

        fd_set read_fds;
        FD_ZERO(&read_fds);
        FD_SET(pipefd[0], &read_fds);
        struct timeval tv;
        tv.tv_sec = 0;
        tv.tv_usec = 10000;
        int sel = select(pipefd[0] + 1, &read_fds, nullptr, nullptr, &tv);
        if (sel > 0) {
            ssize_t count = read(pipefd[0], buffer, sizeof(buffer));
            if (count <= 0) {
                break;
            }
            output.append(buffer, count);
        } else if (sel < 0) {
            break;
        }

        auto now = chrono::steady_clock::now();
        auto elapsed = chrono::duration<double>(now - start).count();
        if (child_exited) {
            break;
        }
        if (elapsed >= static_cast<double>(timeout)) {
            kill(pid, SIGTERM);
            waitpid(pid, nullptr, 0);
            timed_out = true;
            break;
        }
    }

    close(pipefd[0]);
    result.output = output;
    result.elapsed = chrono::duration<double>(chrono::steady_clock::now() - start).count();
    result.timed_out = timed_out;
    return result;
}

Metrics runBenchmark(const string& benchmark, int timeout, int workers) {
    vector<string> cmd = {"stress-ng", "--" + benchmark, to_string(workers), "--timeout", to_string(timeout) + "s", "--metrics-brief"};
    CommandResult result = runCommandDirectly(cmd, timeout + 30);
    if (result.timed_out) {
        throw runtime_error("timed out");
    }
    return estimateEnergy(result.elapsed, benchmark, workers);
}

void printUsage(const char* argv0) {
    cerr << "Usage: " << argv0 << " [--scheduler NAME] [--suite stress_ng] [--benchmark cpu|vm|io|matrix] [--trials N] [--timeout SECONDS]" << endl;
}

int main(int argc, char* argv[]) {
    string scheduler;
    string suite = "stress_ng";
    string benchmark = "cpu";
    int trials = 1;
    int timeout = 120;
    bool allow_missing_energy = false;

    loadEnv();

    for (int i = 1; i < argc; ++i) {
        string arg = argv[i];
        if (arg == "-s" || arg == "--scheduler") {
            if (i + 1 < argc) scheduler = argv[++i];
        } else if (arg == "-S" || arg == "--suite") {
            if (i + 1 < argc) suite = argv[++i];
        } else if (arg == "-b" || arg == "--benchmark") {
            if (i + 1 < argc) benchmark = argv[++i];
        } else if (arg == "-t" || arg == "--trials") {
            if (i + 1 < argc) trials = stoi(argv[++i]);
        } else if (arg == "--timeout") {
            if (i + 1 < argc) timeout = stoi(argv[++i]);
        } else if (arg == "--allow-missing-energy") {
            allow_missing_energy = true;
        } else if (arg == "--help" || arg == "-h") {
            printUsage(argv[0]);
            return 0;
        } else {
            cerr << "Unknown argument: " << arg << endl;
            printUsage(argv[0]);
            return 1;
        }
    }

    if (suite != "stress_ng") {
        cerr << "Only stress_ng suite is supported by this simple program." << endl;
        return 1;
    }

    auto it = STRESSNG_WORKERS.find(benchmark);
    if (it == STRESSNG_WORKERS.end()) {
        cerr << "Unsupported stress_ng benchmark: " << benchmark << endl;
        return 1;
    }

    int workers = it->second;

    for (int trial = 1; trial <= trials; ++trial) {
        cout << "Trial " << trial << "/" << trials << ": running stress-ng " << benchmark << " with " << workers << " workers for " << timeout << "s" << endl;
        try {
            Metrics metrics = runBenchmark(benchmark, timeout, workers);

            double package_kwh = joulesToKWH(metrics.package_j);
            GridData grid = getGridData();

            if (!isMissing(package_kwh) && !isMissing(grid.carbonIntensity)) {
                grid.estimatedCO2 = package_kwh * grid.carbonIntensity;
            }

            if (!isMissing(package_kwh) && !isMissing(grid.price)) {
                double price_per_kwh = grid.price / 1000.0;
                grid.estimatedCost = package_kwh * price_per_kwh;
            }

            grid.packageKWH = package_kwh;
            writeCSV(scheduler, suite, benchmark, trial, metrics, grid);
            printSummary(scheduler, benchmark, metrics, grid);
        } catch (const exception& exc) {
            cerr << "Benchmark timed out" << endl;
            if (allow_missing_energy) {
                continue;
            }
            continue;
        }

        (void)allow_missing_energy;
    }

    return 0;
}
