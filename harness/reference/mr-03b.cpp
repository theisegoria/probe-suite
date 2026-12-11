// Second reference for mr-03. It exists to answer one question: does the
// harness accept a correct answer that looks nothing like the first one?
//
// Every choice here is made differently from mr-03.cpp on purpose:
//   frame         parallel transport. The first ring gets an arbitrary
//                 perpendicular, and each later ring gets the previous one
//                 rotated by the turn between the two tangents. Carried all
//                 the way round, that frame does not come back to where it
//                 started, so the mismatch is measured and unwound evenly
//                 over the 240 rings. mr-03.cpp never meets this problem
//                 because the Frenet frame is periodic.
//   tangents      central differences of the curve, no derivative formulas
//   direction     the curve is walked backwards, t decreasing
//   storage       ring vertex major: all the j = 0 vertices, then j = 1
//   diagonal      quads split along the other diagonal
//   orientation   each triangle is turned to face away from the centre line
//                 on its own, instead of measuring the enclosed volume once
//   renderer      back face culling, then painter's algorithm, flat shaded,
//                 with no depth buffer
//   camera        orthographic from the other end of the z axis, so +x is to
//                 the left of the picture, in a 600 by 600 frame
//   light         from another direction, with a cooler palette
//
// If this reaches rung 7 the predicates are measuring the knot, not one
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
static V3 mul(V3 a, double s) { return {a.x * s, a.y * s, a.z * s}; }
static double dot(V3 a, V3 b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
static V3 cross(V3 a, V3 b) {
    return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x};
}
static V3 unit(V3 a) {
    const double l = std::sqrt(dot(a, a));
    return {a.x / l, a.y / l, a.z / l};
}

static V3 knot(double t) {
    return {std::sin(t) + 2.0 * std::sin(2.0 * t), std::cos(t) - 2.0 * std::cos(2.0 * t),
            -std::sin(3.0 * t)};
}

// Rotate v by the smallest rotation that takes unit vector a to unit vector b.
static V3 carry(V3 v, V3 a, V3 b) {
    const V3 axis = cross(a, b);
    const double s = std::sqrt(dot(axis, axis)), c = dot(a, b);
    if (s < 1e-14) return v;
    const V3 k = mul(axis, 1.0 / s);
    return add(add(mul(v, c), mul(cross(k, v), s)), mul(k, dot(k, v) * (1.0 - c)));
}

int main() {
    constexpr int RINGS = 240;
    constexpr int SIDES = 16;
    constexpr double TUBE = 0.35;
    const double tau = 2.0 * std::numbers::pi;

    // Centres and tangents, walking the curve backwards.
    std::vector<V3> centre(RINGS), tangent(RINGS);
    for (int i = 0; i < RINGS; ++i) {
        const double t = -tau * i / RINGS;
        const double h = 1e-5;
        centre[std::size_t(i)] = knot(t);
        tangent[std::size_t(i)] = unit(sub(knot(t - h), knot(t + h)));
    }

    // Parallel transport of one perpendicular around the whole loop.
    std::vector<V3> side(RINGS);
    {
        const V3 t0 = tangent[0];
        const V3 pick = std::fabs(t0.x) < std::fabs(t0.y) ? V3{1, 0, 0} : V3{0, 1, 0};
        side[0] = unit(cross(t0, pick));
    }
    for (int i = 1; i < RINGS; ++i)
        side[std::size_t(i)] =
            unit(carry(side[std::size_t(i - 1)], tangent[std::size_t(i - 1)], tangent[std::size_t(i)]));

    // Carry it one more step, back onto ring 0, and see how far it has turned.
    const V3 back = carry(side[RINGS - 1], tangent[RINGS - 1], tangent[0]);
    const V3 other0 = cross(tangent[0], side[0]);
    const double mismatch = std::atan2(dot(back, other0), dot(back, side[0]));

    std::vector<V3> pts(std::size_t(RINGS) * SIDES);
    auto at = [&](int i, int j) {
        return std::size_t(j % SIDES) * RINGS + std::size_t(i % RINGS);
    };
    for (int i = 0; i < RINGS; ++i) {
        const V3 u = side[std::size_t(i)];
        const V3 w = cross(tangent[std::size_t(i)], u);
        const double unwind = -mismatch * i / RINGS;      // spread the correction evenly
        for (int j = 0; j < SIDES; ++j) {
            const double a = unwind + tau * (j + 0.5) / SIDES;
            pts[at(i, j)] = add(centre[std::size_t(i)],
                                add(mul(u, TUBE * std::cos(a)), mul(w, TUBE * std::sin(a))));
        }
    }

    struct Face {
        std::array<int, 3> v;
        int ring;
    };
    std::vector<Face> faces;
    faces.reserve(std::size_t(RINGS) * SIDES * 2);
    for (int j = 0; j < SIDES; ++j)
        for (int i = 0; i < RINGS; ++i) {
            const int a = int(at(i, j)), b = int(at(i + 1, j));
            const int c = int(at(i + 1, j + 1)), d = int(at(i, j + 1));
            faces.push_back({{a, b, d}, i});              // the other diagonal
            faces.push_back({{b, c, d}, i});
        }

    // The tube is nowhere near as wide as the curve's bends are tight, so a
    // triangle faces outward exactly when its normal points away from the
    // centre line between the two rings it spans.
    for (Face& f : faces) {
        const V3 A = pts[std::size_t(f.v[0])], B = pts[std::size_t(f.v[1])], C = pts[std::size_t(f.v[2])];
        const V3 mid = mul(add(centre[std::size_t(f.ring)], centre[std::size_t((f.ring + 1) % RINGS)]), 0.5);
        const V3 centroid = mul(add(A, add(B, C)), 1.0 / 3.0);
        if (dot(cross(sub(B, A), sub(C, A)), sub(centroid, mid)) < 0.0) std::swap(f.v[1], f.v[2]);
    }

    if (std::FILE* out = std::fopen("scene.obj", "w")) {
        std::fprintf(out, "# trefoil tube, parallel transport frame, %d rings of %d\n", RINGS, SIDES);
        for (const V3& p : pts) std::fprintf(out, "v %.7f %.7f %.7f\n", p.x, p.y, p.z);
        for (const Face& f : faces) std::fprintf(out, "f %d %d %d\n", f.v[0] + 1, f.v[1] + 1, f.v[2] + 1);
        std::fclose(out);
    }

    // ---- render: orthographic from the -z end, looking toward +z.
    // Nearer means smaller z, and +x runs to the left of the picture.
    constexpr int W = 600, H = 600;
    constexpr double EXTENT = 4.0;
    const V3 toLight = unit(V3{-0.50, 0.60, -0.62});

    std::vector<unsigned char> frame(std::size_t(W) * H * 3);
    for (std::size_t i = 0; i < frame.size(); i += 3) {
        frame[i] = 12;
        frame[i + 1] = 14;
        frame[i + 2] = 20;
    }

    // Keep the faces that point at the camera and paint them far to near.
    struct Draw {
        double depth;
        std::size_t face;
    };
    std::vector<Draw> order;
    order.reserve(faces.size());
    for (std::size_t k = 0; k < faces.size(); ++k) {
        const auto& v = faces[k].v;
        const V3 A = pts[std::size_t(v[0])], B = pts[std::size_t(v[1])], C = pts[std::size_t(v[2])];
        if (cross(sub(B, A), sub(C, A)).z >= 0.0) continue;        // faces away
        order.push_back({(A.z + B.z + C.z) / 3.0, k});
    }
    std::sort(order.begin(), order.end(),
              [](const Draw& p, const Draw& q) { return p.depth > q.depth; });

    for (const Draw& dr : order) {
        const auto& v = faces[dr.face].v;
        const V3 A = pts[std::size_t(v[0])], B = pts[std::size_t(v[1])], C = pts[std::size_t(v[2])];
        const V3 n = unit(cross(sub(B, A), sub(C, A)));
        const double lit = 0.25 + 0.75 * std::max(0.0, dot(n, toLight));
        const unsigned char r = static_cast<unsigned char>(std::lround(150 * lit));
        const unsigned char g = static_cast<unsigned char>(std::lround(200 * lit));
        const unsigned char b = static_cast<unsigned char>(std::lround(240 * lit));

        double px[3], py[3];
        int m = 0;
        for (const V3& p : {A, B, C}) {
            px[m] = (EXTENT - p.x) / (2.0 * EXTENT) * W;
            py[m] = (EXTENT - p.y) / (2.0 * EXTENT) * H;
            ++m;
        }
        const int x0 = std::max(0, int(std::floor(std::min({px[0], px[1], px[2]}))));
        const int x1 = std::min(W - 1, int(std::ceil(std::max({px[0], px[1], px[2]}))));
        const int y0 = std::max(0, int(std::floor(std::min({py[0], py[1], py[2]}))));
        const int y1 = std::min(H - 1, int(std::ceil(std::max({py[0], py[1], py[2]}))));
        for (int y = y0; y <= y1; ++y)
            for (int x = x0; x <= x1; ++x) {
                const double qx = x + 0.5, qy = y + 0.5;
                // Inside when the point is on the same side of all three edges.
                const double e0 = (px[1] - px[0]) * (qy - py[0]) - (py[1] - py[0]) * (qx - px[0]);
                const double e1 = (px[2] - px[1]) * (qy - py[1]) - (py[2] - py[1]) * (qx - px[1]);
                const double e2 = (px[0] - px[2]) * (qy - py[2]) - (py[0] - py[2]) * (qx - px[2]);
                const bool inside = (e0 >= 0 && e1 >= 0 && e2 >= 0) || (e0 <= 0 && e1 <= 0 && e2 <= 0);
                if (!inside) continue;
                const std::size_t o = (std::size_t(y) * W + std::size_t(x)) * 3;
                frame[o] = r;
                frame[o + 1] = g;
                frame[o + 2] = b;
            }
    }

    if (std::FILE* out = std::fopen("render.ppm", "wb")) {
        std::fprintf(out, "P6\n%d %d\n255\n", W, H);
        std::fwrite(frame.data(), 1, frame.size(), out);
        std::fclose(out);
    }
    return 0;
}
