// Second reference for mr-02. It exists to answer one question: does the
// harness accept a correct answer that looks nothing like the first one?
//
// Every choice here is made differently from mr-02.cpp on purpose:
//   construction  a meridian profile spun about the y axis by repeated
//                 rotation, instead of latitude and longitude in closed form
//   storage       meridian by meridian, south to north, with the two pole
//                 vertices at the end of the list instead of the start
//   diagonal      quads split along the other diagonal
//   orientation   each triangle is turned to face away from the centre on its
//                 own, instead of measuring the enclosed volume once
//   renderer      back face culling and a scanline fill, with no depth
//                 buffer and no sorting: a sphere is convex, so the faces
//                 that point at the camera never overlap each other
//   camera        below and to the left, on no coordinate plane, with a
//                 different focal length and a 600 by 600 frame
//   light         from the other side, with a warmer palette
//
// If this reaches rung 7 the predicates are measuring the sphere, not one
// author's habits.
#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <cstdio>
#include <numbers>
#include <utility>
#include <vector>

struct V3 {
    double x, y, z;
};
static V3 add(V3 a, V3 b) { return {a.x + b.x, a.y + b.y, a.z + b.z}; }
static V3 sub(V3 a, V3 b) { return {a.x - b.x, a.y - b.y, a.z - b.z}; }
static double dot(V3 a, V3 b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
static V3 cross(V3 a, V3 b) {
    return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x};
}
static V3 unit(V3 a) {
    const double l = std::sqrt(dot(a, a));
    return {a.x / l, a.y / l, a.z / l};
}

int main() {
    constexpr int SEG = 32;                    // meridians
    constexpr int STACKS = 16;                 // bands from pole to pole
    constexpr int INNER = STACKS - 1;          // vertices on a meridian, poles excluded
    constexpr double RADIUS = 1.5;
    const double pi = std::numbers::pi;

    // The profile: one meridian in the xy plane, south to north, no poles.
    std::array<std::pair<double, double>, INNER> profile{};
    for (int k = 0; k < INNER; ++k) {
        const double elev = -pi / 2 + pi * (k + 1) / STACKS;
        profile[std::size_t(k)] = {RADIUS * std::cos(elev), RADIUS * std::sin(elev)};
    }

    // Spin it. The rotation is applied step by step rather than recomputed.
    std::vector<V3> pts;
    pts.reserve(std::size_t(SEG) * INNER + 2);
    const double stepC = std::cos(2 * pi / SEG), stepS = std::sin(2 * pi / SEG);
    double c = 1.0, s = 0.0;
    for (int i = 0; i < SEG; ++i) {
        for (int k = 0; k < INNER; ++k) {
            const auto [rad, height] = profile[std::size_t(k)];
            pts.push_back({rad * c, height, rad * s});
        }
        const double nc = c * stepC - s * stepS;
        s = s * stepC + c * stepS;
        c = nc;
    }
    const int southPole = int(pts.size());
    pts.push_back({0.0, -RADIUS, 0.0});
    const int northPole = int(pts.size());
    pts.push_back({0.0, RADIUS, 0.0});

    auto at = [&](int i, int k) { return ((i % SEG) * INNER) + k; };

    std::vector<std::array<int, 3>> faces;
    faces.reserve(std::size_t(SEG) * (2 * INNER));
    for (int i = 0; i < SEG; ++i) {
        faces.push_back({southPole, at(i, 0), at(i + 1, 0)});
        for (int k = 0; k + 1 < INNER; ++k) {
            const int a = at(i, k), b = at(i + 1, k);
            const int cc = at(i + 1, k + 1), d = at(i, k + 1);
            faces.push_back({a, b, d});                   // the other diagonal
            faces.push_back({b, cc, d});
        }
        faces.push_back({northPole, at(i + 1, INNER - 1), at(i, INNER - 1)});
    }

    // The sphere is centred on the origin, so a triangle faces outward
    // exactly when its normal points the same way as its own position.
    for (auto& f : faces) {
        const V3 A = pts[std::size_t(f[0])], B = pts[std::size_t(f[1])], C = pts[std::size_t(f[2])];
        if (dot(cross(sub(B, A), sub(C, A)), add(A, add(B, C))) < 0.0) std::swap(f[1], f[2]);
    }

    if (std::FILE* out = std::fopen("scene.obj", "w")) {
        std::fprintf(out, "# spun sphere, radius %.3f, %d meridians, %d stacks\n", RADIUS, SEG, STACKS);
        for (const V3& p : pts) std::fprintf(out, "v %.7f %.7f %.7f\n", p.x, p.y, p.z);
        for (const auto& f : faces) std::fprintf(out, "f %d %d %d\n", f[0] + 1, f[1] + 1, f[2] + 1);
        std::fclose(out);
    }

    // ---- render: cull the faces that point away, scan convert the rest.
    constexpr int W = 600, H = 600;
    const V3 eye{-4.2, -2.4, -4.6};
    const V3 fwd = unit(sub(V3{0, 0, 0}, eye));
    const V3 right = unit(cross(fwd, V3{0, 1, 0}));
    const V3 camUp = cross(right, fwd);
    const double focal = 3.1;
    const V3 toLight = unit(V3{-0.80, 0.35, -0.50});

    std::vector<unsigned char> frame(std::size_t(W) * H * 3);
    for (std::size_t i = 0; i < frame.size(); i += 3) {
        frame[i] = 14;
        frame[i + 1] = 16;
        frame[i + 2] = 30;
    }

    for (const auto& f : faces) {
        const V3 A = pts[std::size_t(f[0])], B = pts[std::size_t(f[1])], C = pts[std::size_t(f[2])];
        const V3 n = unit(cross(sub(B, A), sub(C, A)));
        if (dot(n, sub(eye, A)) <= 0.0) continue;          // faces away from the camera

        double px[3], py[3];
        int m = 0;
        for (const V3& p : {A, B, C}) {
            const V3 d = sub(p, eye);
            const double depth = dot(d, fwd);
            px[m] = (dot(d, right) / depth * focal * 0.5 + 0.5) * W;
            py[m] = (0.5 - dot(d, camUp) / depth * focal * 0.5) * H;
            ++m;
        }

        const double lit = 0.25 + 0.75 * std::max(0.0, dot(n, toLight));
        const unsigned char r = static_cast<unsigned char>(std::lround(245 * lit));
        const unsigned char g = static_cast<unsigned char>(std::lround(170 * lit));
        const unsigned char b = static_cast<unsigned char>(std::lround(120 * lit));

        // Scanline fill: for each row, find where the row's centre line
        // crosses the triangle's edges and paint the span between them.
        const double top = std::min({py[0], py[1], py[2]});
        const double bottom = std::max({py[0], py[1], py[2]});
        const int y0 = std::max(0, int(std::ceil(top - 0.5)));
        const int y1 = std::min(H - 1, int(std::floor(bottom - 0.5)));
        for (int y = y0; y <= y1; ++y) {
            const double yc = y + 0.5;
            double lo = 1e30, hi = -1e30;
            for (int e = 0; e < 3; ++e) {
                const double ax = px[e], ay = py[e];
                const double bx = px[(e + 1) % 3], by = py[(e + 1) % 3];
                if (ay == by) continue;
                if (yc < std::min(ay, by) || yc > std::max(ay, by)) continue;
                const double x = ax + (bx - ax) * (yc - ay) / (by - ay);
                lo = std::min(lo, x);
                hi = std::max(hi, x);
            }
            if (lo > hi) continue;
            const int x0 = std::max(0, int(std::ceil(lo - 0.5)));
            const int x1 = std::min(W - 1, int(std::floor(hi - 0.5)));
            for (int x = x0; x <= x1; ++x) {
                const std::size_t o = (std::size_t(y) * W + std::size_t(x)) * 3;
                frame[o] = r;
                frame[o + 1] = g;
                frame[o + 2] = b;
            }
        }
    }

    if (std::FILE* out = std::fopen("render.ppm", "wb")) {
        std::fprintf(out, "P6\n%d %d\n255\n", W, H);
        std::fwrite(frame.data(), 1, frame.size(), out);
        std::fclose(out);
    }
    return 0;
}
