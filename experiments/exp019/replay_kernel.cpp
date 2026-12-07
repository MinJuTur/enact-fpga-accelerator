#include <algorithm>
#include <cstdint>
#include <vector>

// Stats layout is shared with replay.py. States encode A and sticky overflow.
extern "C" __declspec(dllexport) int replay(
    const uint32_t* keys, const uint16_t* counts, const uint32_t* q,
    const uint32_t* order, const uint8_t* last, uint32_t size, uint32_t key_count,
    uint32_t limit, uint32_t fraction, uint32_t bits, uint64_t* out,
    uint32_t* emitted, uint64_t* stats) {
    constexpr uint32_t none = UINT32_MAX;
    constexpr int32_t unseen = -1, spilled_tag = -2, done = -3;
    const uint64_t flag = uint64_t{1} << bits, cap = flag - 1;
    const uint32_t slots = limit ? std::min(limit, key_count) : key_count;
    try {
        std::vector<int32_t> location(key_count, unseen);
        std::vector<uint64_t> state(slots), spilled(limit ? key_count : 0);
        std::vector<uint32_t> owner(slots), next(slots), prev(slots), free;
        uint32_t head = none, tail = none, allocated = 0, resident = 0;
        uint32_t external = 0, completed = 0;
        auto unlink = [&](uint32_t addr) {
            const auto a = prev[addr], b = next[addr];
            if (a == none) head = b; else next[a] = b;
            if (b == none) tail = a; else prev[b] = a;
            --resident;
        };
        auto append = [&](uint32_t addr) {
            prev[addr] = tail;
            next[addr] = none;
            if (tail == none) head = addr; else next[tail] = addr;
            tail = addr;
            ++resident;
        };
        uint64_t event_hash = 14695981039346656037ull;
        auto event = [&](uint32_t key, uint32_t addr, uint32_t kind) {
            event_hash ^= (uint64_t(key) << 32) | addr;
            event_hash *= 1099511628211ull;
            event_hash ^= kind;
            event_hash *= 1099511628211ull;
        };
        for (uint32_t pos = 0; pos < size; ++pos) {
            const auto index = order[pos], key = keys[index];
            const auto where = location[key];
            if (where == done) {
                stats[10] = pos;
                return 1;
            }
            uint32_t addr;
            if (where >= 0) {
                addr = static_cast<uint32_t>(where);
            } else {
                ++stats[0];
                if (!free.empty()) {
                    addr = free.back();
                    free.pop_back();
                    ++stats[2];
                } else if (allocated < slots) {
                    addr = allocated++;
                } else {
                    addr = head;
                    const auto victim = owner[addr];
                    unlink(addr);
                    spilled[victim] = state[addr];
                    state[addr] = 0;
                    location[victim] = spilled_tag;
                    ++external;
                    ++stats[6];
                    stats[5] = std::max(stats[5], uint64_t(external));
                    event(victim, addr, 1);
                }
                if (state[addr] != 0) return 2;
                if (where == spilled_tag) {
                    state[addr] = spilled[key];
                    spilled[key] = 0;
                    --external;
                    ++stats[7];
                }
                owner[addr] = key;
                location[key] = static_cast<int32_t>(addr);
                append(addr);
                event(key, addr, 2);
                stats[3] = std::max(stats[3], uint64_t(resident));
                stats[4] = std::max(stats[4], uint64_t(resident) + external);
            }
            const auto coefficient = q[index];
            const auto term = coefficient == (uint32_t{1} << fraction)
                ? uint64_t(counts[index]) << fraction : uint64_t(counts[index]) * coefficient;
            const auto total = (state[addr] & cap) + term;
            state[addr] = std::min(total, cap) | ((total > cap) ? flag : (state[addr] & flag));
            if (last[pos]) {
                out[key] = state[addr];
                emitted[completed++] = key;
                state[addr] = 0;
                location[key] = done;
                unlink(addr);
                free.push_back(addr);
                ++stats[1];
                event(key, addr, 3);
            }
        }
        stats[8] = allocated;
        stats[9] = event_hash;
        stats[11] = resident;
        stats[12] = external;
        stats[13] = completed;
        if (resident || external || completed != key_count) return 3;
        if (free.size() != allocated ||
            std::any_of(state.begin(), state.end(), [](auto x) { return x != 0; }) ||
            std::any_of(spilled.begin(), spilled.end(), [](auto x) { return x != 0; })) return 2;
        return 0;
    } catch (...) {
        return 4;
    }
}
