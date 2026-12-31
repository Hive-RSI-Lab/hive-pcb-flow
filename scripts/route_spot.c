/* The search and the stamping of route_spot.py: one net's cheapest way from
 * its joined copper to any piece still apart, on a grid where other nets'
 * movable routes cost instead of block. */
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

typedef struct { float f, g; int32_t n; } Ent;
typedef struct { Ent *a; size_t len, cap; } Heap;

static int push(Heap *h, float f, float g, int32_t n)
{
    if (h->len == h->cap) {
        size_t cap = h->cap ? h->cap * 2 : 1 << 16;
        Ent *a = realloc(h->a, cap * sizeof(Ent));
        if (!a) return -1;
        h->a = a;
        h->cap = cap;
    }
    size_t i = h->len++;
    while (i) {
        size_t p = (i - 1) / 2;
        if (h->a[p].f <= f) break;
        h->a[i] = h->a[p];
        i = p;
    }
    h->a[i] = (Ent){f, g, n};
    return 0;
}

static Ent pop(Heap *h)
{
    Ent top = h->a[0], e = h->a[--h->len];
    size_t i = 0, n = h->len;
    for (;;) {
        size_t c = 2 * i + 1;
        if (c >= n) break;
        if (c + 1 < n && h->a[c + 1].f < h->a[c].f) c++;
        if (h->a[c].f >= e.f) break;
        h->a[i] = h->a[c];
        i = c;
    }
    if (n) h->a[i] = e;
    return top;
}

/* Add val to every cell within r of the segment, once per id. x and y are in
 * cells from the grid's corner. mark holds the last id that touched a cell. */
void spot_stamp(int nx, int ny, double x1, double y1, double x2, double y2,
                double r, float val, float *arr, int32_t *mark, int32_t id)
{
    int i0 = (int)floor(fmin(x1, x2) - r), i1 = (int)ceil(fmax(x1, x2) + r);
    int j0 = (int)floor(fmin(y1, y2) - r), j1 = (int)ceil(fmax(y1, y2) + r);
    if (i0 < 0) i0 = 0;
    if (j0 < 0) j0 = 0;
    if (i1 >= nx) i1 = nx - 1;
    if (j1 >= ny) j1 = ny - 1;
    double dx = x2 - x1, dy = y2 - y1, l2 = dx * dx + dy * dy, r2 = r * r - 1e-9;
    for (int j = j0; j <= j1; j++)
        for (int i = i0; i <= i1; i++) {
            double t = l2 > 0 ? ((i - x1) * dx + (j - y1) * dy) / l2 : 0;
            t = t < 0 ? 0 : t > 1 ? 1 : t;
            double ex = i - x1 - t * dx, ey = j - y1 - t * dy;
            int64_t c = (int64_t)j * nx + i;
            if (ex * ex + ey * ey < r2 && mark[c] != id) {
                mark[c] = id;
                arr[c] += val;
            }
        }
}

/* 1 when a layer change at cell c, reached at node n, stands nearer than
 * hh cells to one this path made shortly before (not the same cell). */
static int near_own_via(const int32_t *prev, int64_t N, int nx, int32_t n,
                        double hh)
{
    int64_t c0 = n % N;
    int x0 = (int)(c0 % nx), y0 = (int)(c0 / nx);
    int steps = (int)(hh * 4) + 2;
    while (steps-- > 0) {
        int32_t p = prev[n];
        if (p < 0) {
            if (p == -1) return 0;
            int64_t c = n % N;      /* rose out of a plane at c */
            double dx = c % nx - x0, dy = c / nx - y0;
            return c != c0 && dx * dx + dy * dy < hh * hh;
        }
        if (p / N != n / N) {
            int64_t c = n % N;
            double dx = c % nx - x0, dy = c / nx - y0;
            if (c != c0 && dx * dx + dy * dy < hh * hh) return 1;
        }
        n = p;
    }
    return 0;
}

/* 0 found, 1 no path, 4 out of memory. blk, cost, src, dst: K*nx*ny; vblk,
 * vcost, src_pl, dst_pl: nx*ny. prev: the node before, -1 a start, -2 a start
 * by a via out of the plane. *found: the end node; *drop 1 when it ends in a
 * via into the target's plane. box: the target's bounds in cells. */
int spot_route(int nx, int ny, int K, const uint8_t *blk, const uint8_t *vblk,
               const float *cost, const float *vcost, const uint8_t *src,
               const uint8_t *dst, const uint8_t *src_pl, const uint8_t *dst_pl,
               double via_cost, double hh, const int *bx, int32_t *prev,
               int32_t *found, int *drop, double *total_cost)
{
    static const int DI[8] = {1, -1, 0, 0, 1, 1, -1, -1};
    static const int DJ[8] = {0, 0, 1, -1, 1, -1, 1, -1};
    const float DIAG = 1.41421356f;
    int64_t N = (int64_t)nx * ny, total = K * N;
    Heap h = {0};
    int rc = 1;
    float *dist = malloc(total * sizeof(float));
    if (!dist) { rc = 4; goto done; }
    for (int64_t n = 0; n < total; n++) dist[n] = INFINITY;
    /* A via needs a free cell only on the two layers it joins: vblk has what
     * its barrel must miss on the others, where a no-track area may allow it. */
#define HX(I) ((I) < bx[0] ? bx[0] - (I) : (I) > bx[2] ? (I) - bx[2] : 0)
#define HY(J) ((J) < bx[1] ? bx[1] - (J) : (J) > bx[3] ? (J) - bx[3] : 0)
#define PUSH(G, NN, I, J) do { int hx = HX(I), hy = HY(J); \
        float hv = hx > hy ? hx + 0.41421f * hy : hy + 0.41421f * hx; \
        if (push(&h, (G) + hv, (G), (NN))) { rc = 4; goto done; } } while (0)
    for (int k = 0; k < K; k++)
        for (int64_t c = 0; c < N; c++)
            if (src[k * N + c] && !blk[k * N + c]) {
                dist[k * N + c] = 0;
                prev[k * N + c] = -1;
                PUSH(0.0f, (int32_t)(k * N + c), (int)(c % nx), (int)(c / nx));
            }
    if (src_pl)
        for (int64_t c = 0; c < N; c++)
            if (src_pl[c] && !vblk[c])
                for (int k = 0; k < K; k++) {
                    if (blk[k * N + c]) continue;
                    float g = (float)via_cost + vcost[c];
                    if (g < dist[k * N + c]) {
                        dist[k * N + c] = g;
                        prev[k * N + c] = -2;
                        PUSH(g, (int32_t)(k * N + c), (int)(c % nx), (int)(c / nx));
                    }
                }
    while (h.len) {
        Ent e = pop(&h);
        if (e.n < 0) {
            *found = -2 - e.n; *drop = 1; *total_cost = e.g; rc = 0; goto done;
        }
        if (e.g > dist[e.n]) continue;
        int k = (int)(e.n / N);
        int64_t c = e.n % N;
        if (dst[e.n]) { *found = e.n; *drop = 0; *total_cost = e.g; rc = 0; goto done; }
        int i = (int)(c % nx), j = (int)(c / nx);
        const uint8_t *b = blk + k * N;
        for (int m = 0; m < 8; m++) {
            int ii = i + DI[m], jj = j + DJ[m];
            if (ii < 0 || ii >= nx || jj < 0 || jj >= ny) continue;
            int64_t c2 = (int64_t)jj * nx + ii;
            if (b[c2]) continue;
            if (m > 3 && b[(int64_t)j * nx + ii] && b[(int64_t)jj * nx + i]) continue;
            float ng = e.g + (m > 3 ? DIAG : 1.0f) * cost[k * N + c2];
            int64_t n2 = k * N + c2;
            if (ng < dist[n2]) {
                dist[n2] = ng;
                prev[n2] = e.n;
                PUSH(ng, (int32_t)n2, ii, jj);
            }
        }
        if (!vblk[c] && !near_own_via(prev, N, nx, e.n, hh)) {
            float ng = e.g + (float)via_cost + vcost[c];
            for (int k2 = 0; k2 < K; k2++) {
                int64_t n2 = k2 * N + c;
                if (k2 != k && !blk[n2] && ng < dist[n2]) {
                    dist[n2] = ng;
                    prev[n2] = e.n;
                    PUSH(ng, (int32_t)n2, i, j);
                }
            }
            if (dst_pl && dst_pl[c] && push(&h, ng, ng, -2 - e.n)) { rc = 4; goto done; }
        }
    }
done:
    free(h.a);
    free(dist);
    return rc;
}
