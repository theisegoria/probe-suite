// Reference solution for mr-03. Its only job is to prove the harness can be
// satisfied: if this does not reach rung 7, the task is unsatisfiable and the
// benchmark is measuring the harness rather than the model.
//
// A tube along a space curve needs a frame at every ring, and the frame at
// the end of the loop has to agree with the frame at the start or the seam
// is joined with a twist. This reference uses the Frenet frame from the
// curve's exact derivatives. The curvature of this trefoil never vanishes,
// so the frame is defined everywhere, and it is periodic, so ring 240 is
// ring 0 and the seam needs no correction.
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
    constexpr int NU = 240, NV = 16;           // rings along the knot, vertices per ring
    constexpr double r = 0.35;
    constexpr double TAU = 2.0 * std::numbers::pi;

    std::vector<V3> verts(NU * NV), vnorm(NU * NV);
    auto idx = [&](int i, int j) { return (i % NU) * NV + (j % NV); };

    for (int i = 0; i < NU; ++i) {
        const double t = TAU * i / NU;
        const V3 c{std::sin(t) + 2 * std::sin(2 * t), std::cos(t) - 2 * std::cos(2 * t),
                   -std::sin(3 * t)};
        const V3 d1{std::cos(t) + 4 * std::cos(2 * t), -std::sin(t) + 4 * std::sin(2 * t),
                    -3 * std::cos(3 * t)};
        const V3 d2{-std::sin(t) - 8 * std::sin(2 * t), -std::cos(t) + 8 * std::cos(2 * t),
                    9 * std::sin(3 * t)};
        const V3 T = norm(d1);
        const V3 B = norm(cross(d1, d2));
        const V3 N = cross(B, T);
        for (int j = 0; j < NV; ++j) {
            const double phi = TAU * j / NV;
            const V3 radial = N * std::cos(phi) + B * std::sin(phi);
            verts[idx(i, j)] = c + radial * r;
            vnorm[idx(i, j)] = radial;
        }
    }

    std::vector<std::array<int, 3>> tris;
    tris.reserve(NU * NV * 2);
    for (int i = 0; i < NU; ++i)
        for (int j = 0; j < NV; ++j) {
            const int a = idx(i, j), b = idx(i + 1, j);
            const int c = idx(i + 1, j + 1), d = idx(i, j + 1);
            tris.push_back({a, b, c});
            tris.push_back({a, c, d});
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
        std::fprintf(f, "# trefoil tube r=%.3f, %d rings of %d\n", r, NU, NV);
        for (const auto& v : verts) std::fprintf(f, "v %.6f %.6f %.6f\n", v.x, v.y, v.z);
        for (const auto& t : tris)
            std::fprintf(f, "f %d %d %d\n", t[0] + 1, t[1] + 1, t[2] + 1);
        std::fclose(f);
    }

    // Orthographic camera on the +z side looking toward -z. The picture is
    // the square -4..4 in x and y, +x to the right and +y up. Nearer means
    // larger z, and the depth buffer decides which strand is on top at each
    // of the three crossings.
    constexpr int W = 512, H = 512;
    constexpr double HALF = 4.0;
    std::vector<double> depth(W * H, -1e30);
    std::vector<std::array<unsigned char, 3>> fb(W * H, {16, 20, 28});
    const V3 light = norm(V3{0.35, 0.55, 0.75});

    for (const auto& t : tris) {
        std::array<double, 3> sx{}, sy{};
        for (int m = 0; m < 3; ++m) {
            sx[m] = (verts[t[m]].x + HALF) / (2 * HALF) * W;
            sy[m] = (HALF - verts[t[m]].y) / (2 * HALF) * H;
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
                const double z = w0 * verts[t[0]].z + w1 * verts[t[1]].z + w2 * verts[t[2]].z;
                const std::size_t o = std::size_t(y) * W + x;
                if (z <= depth[o]) continue;
                depth[o] = z;
                // The tube is round, so shade it round: interpolate the
                // radial directions rather than using the facet normal.
                const V3 n = norm(vnorm[t[0]] * w0 + vnorm[t[1]] * w1 + vnorm[t[2]] * w2);
                const double lam = std::max(0.0, dot(n, light));
                const double shade = 0.20 + 0.80 * lam;
                fb[o] = {static_cast<unsigned char>(std::lround(240 * shade)),
                         static_cast<unsigned char>(std::lround(150 * shade)),
                         static_cast<unsigned char>(std::lround(95 * shade))};
            }
    }

    if (std::FILE* f = std::fopen("render.ppm", "wb")) {
        std::fprintf(f, "P6\n%d %d\n255\n", W, H);
        std::fwrite(fb.data(), 3, std::size_t(W) * H, f);
        std::fclose(f);
    }
    return 0;
}
