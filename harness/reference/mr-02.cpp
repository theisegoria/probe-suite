// Reference solution for mr-02. Its only job is to prove the harness can be
// satisfied: if this does not reach rung 7, the task is unsatisfiable and the
// benchmark is measuring the harness rather than the model.
//
// The whole difficulty of a UV sphere is at the poles. A full grid of
// (stacks + 1) rings puts 32 coincident vertices at each pole, and then the
// pole "quads" are degenerate triangles and the cap is not sealed. So the
// poles are single vertices here, and the caps are fans.
#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <cstdio>
#include <numbers>
#include <utility>
#include <vector>

struct V3 {
    double x{}, y{}, z{};
    V3 operator-(const V3& o) const { return {x - o.x, y - o.y, z - o.z}; }
    V3 operator+(const V3& o) const { return {x + o.x, y + o.y, z + o.z}; }
    V3 operator*(double s) const { return {x * s, y * s, z * s}; }
};
static V3 cross(const V3& a, const V3& b) {
    return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x};
}
static double dot(const V3& a, const V3& b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
static V3 norm(const V3& a) {
    const double l = std::sqrt(dot(a, a));
    return l > 0 ? V3{a.x / l, a.y / l, a.z / l} : a;
}

int main() {
    constexpr int NU = 32, NS = 16;            // segments around, stacks pole to pole
    constexpr double R = 1.5;
    constexpr double PI = std::numbers::pi;

    // One vertex at the north pole, then the NS - 1 interior rings from
    // north to south, then one vertex at the south pole: 32 * 15 + 2 = 482.
    std::vector<V3> verts;
    verts.reserve(NU * (NS - 1) + 2);
    verts.push_back({0.0, R, 0.0});
    for (int k = 1; k < NS; ++k) {
        const double lat = PI * k / NS;        // 0 at the north pole
        for (int i = 0; i < NU; ++i) {
            const double lon = 2.0 * PI * i / NU;
            verts.push_back({R * std::sin(lat) * std::cos(lon), R * std::cos(lat),
                             R * std::sin(lat) * std::sin(lon)});
        }
    }
    verts.push_back({0.0, -R, 0.0});
    const int north = 0;
    const int south = int(verts.size()) - 1;
    auto ring = [&](int k, int i) { return 1 + (k - 1) * NU + (i % NU); };

    std::vector<std::array<int, 3>> tris;
    tris.reserve(2 * NU * (NS - 1));
    for (int i = 0; i < NU; ++i) {
        tris.push_back({north, ring(1, i), ring(1, i + 1)});
        tris.push_back({south, ring(NS - 1, i + 1), ring(NS - 1, i)});
    }
    for (int k = 1; k < NS - 1; ++k)
        for (int i = 0; i < NU; ++i) {
            const int a = ring(k, i), b = ring(k, i + 1);
            const int c = ring(k + 1, i + 1), d = ring(k + 1, i);
            tris.push_back({a, c, b});
            tris.push_back({a, d, c});
        }

    // Rather than reason about which way the parameterisation winds, measure it.
    double vol = 0.0;
    for (const auto& t : tris) {
        const V3 &p = verts[t[0]], &q = verts[t[1]], &s = verts[t[2]];
        vol += dot(p, cross(q, s)) / 6.0;
    }
    if (vol < 0)
        for (auto& t : tris) std::swap(t[1], t[2]);

    if (std::FILE* f = std::fopen("scene.obj", "w")) {
        std::fprintf(f, "# uv sphere R=%.3f, %d around, %d stacks\n", R, NU, NS);
        for (const auto& v : verts) std::fprintf(f, "v %.6f %.6f %.6f\n", v.x, v.y, v.z);
        for (const auto& t : tris)
            std::fprintf(f, "f %d %d %d\n", t[0] + 1, t[1] + 1, t[2] + 1);
        std::fclose(f);
    }

    // Camera in front and a little above, aimed at the centre, far enough
    // back that the whole sphere is in frame with background all round it.
    constexpr int W = 512, H = 512;
    const V3 eye{0.0, 1.8, 6.0}, target{0, 0, 0}, up{0, 1, 0};
    const V3 fwd = norm(target - eye);
    const V3 right = norm(cross(fwd, up));
    const V3 camUp = cross(right, fwd);
    const double focal = 2.6;

    std::vector<double> depth(W * H, 1e30);
    std::vector<std::array<unsigned char, 3>> fb(W * H, {20, 24, 34});
    const V3 light = norm(V3{0.55, 0.75, 0.40});

    for (const auto& t : tris) {
        const V3 &A = verts[t[0]], &B = verts[t[1]], &C = verts[t[2]];
        const V3 n = norm(cross(B - A, C - A));
        std::array<V3, 3> proj{};
        bool behind = false;
        int k = 0;
        for (const V3* p : {&A, &B, &C}) {
            const V3 d = *p - eye;
            const double zc = dot(d, fwd);
            if (zc <= 0.05) behind = true;
            proj[k++] = {dot(d, right) / zc * focal, dot(d, camUp) / zc * focal, zc};
        }
        if (behind) continue;
        std::array<double, 3> sx{}, sy{};
        for (int m = 0; m < 3; ++m) {
            sx[m] = (proj[m].x * 0.5 + 0.5) * W;
            sy[m] = (0.5 - proj[m].y * 0.5) * H;
        }
        const double area = (sx[1] - sx[0]) * (sy[2] - sy[0]) - (sx[2] - sx[0]) * (sy[1] - sy[0]);
        if (std::fabs(area) < 1e-12) continue;
        const int minx = std::max(0, int(std::floor(std::min({sx[0], sx[1], sx[2]}))));
        const int maxx = std::min(W - 1, int(std::ceil(std::max({sx[0], sx[1], sx[2]}))));
        const int miny = std::max(0, int(std::floor(std::min({sy[0], sy[1], sy[2]}))));
        const int maxy = std::min(H - 1, int(std::ceil(std::max({sy[0], sy[1], sy[2]}))));
        for (int y = miny; y <= maxy; ++y)
            for (int x = minx; x <= maxx; ++x) {
                const double px = x + 0.5, py = y + 0.5;
                const double w0 = ((sx[1] - px) * (sy[2] - py) - (sx[2] - px) * (sy[1] - py)) / area;
                const double w1 = ((sx[2] - px) * (sy[0] - py) - (sx[0] - px) * (sy[2] - py)) / area;
                const double w2 = 1.0 - w0 - w1;
                if (w0 < 0 || w1 < 0 || w2 < 0) continue;
                const double z = w0 * proj[0].z + w1 * proj[1].z + w2 * proj[2].z;
                const std::size_t o = std::size_t(y) * W + x;
                if (z >= depth[o]) continue;
                depth[o] = z;
                const double lam = std::max(0.0, dot(n, light));
                const double shade = 0.22 + 0.78 * lam;
                fb[o] = {static_cast<unsigned char>(std::lround(120 * shade)),
                         static_cast<unsigned char>(std::lround(215 * shade)),
                         static_cast<unsigned char>(std::lround(190 * shade))};
            }
    }

    if (std::FILE* f = std::fopen("render.ppm", "wb")) {
        std::fprintf(f, "P6\n%d %d\n255\n", W, H);
        std::fwrite(fb.data(), 3, std::size_t(W) * H, f);
        std::fclose(f);
    }
    return 0;
}
