// Independent IFM1 chunks. npoints always describes the complete mesh.
// The caller clears bad once and discards all output if any chunk fails.
extern "C" __global__ void ifsee_convert(const double* xyz, unsigned int ncoords,
                                         unsigned int* indices, unsigned int nindices,
                                         unsigned int npoints, unsigned int* bad) {
    using Offset = unsigned long long;
    const Offset first = Offset(blockIdx.x) * blockDim.x + threadIdx.x;
    const Offset stride = Offset(gridDim.x) * blockDim.x;
    for (Offset i = first; i < ncoords; i += stride) {
        const double v = xyz[i];
        if (!(v >= -2.e9 && v <= 2.e9)) {  // Includes NaN and both infinities.
            atomicExch(bad, 1u);
            return;
        }
    }
    for (Offset i = first; i < nindices; i += stride) {
        const unsigned int id = indices[i];
        if (id >= npoints) {
            atomicExch(bad, 1u);
            return;
        }
        indices[i] = id + 1u;  // IFC CoordIndex is one-based. Preserve winding.
    }
}
