"""Two exact dynamic indexes for positive append-only vote updates."""
from bisect import bisect_left, insort_right
from fractions import Fraction


class Bisect:
    def __init__(self,meter=None):
        self.by_file = {}
        self.order = []
        self.end = 0

    def step(self,paths):
        weight = Fraction(1,len(paths))
        self.end += len(paths)
        ordered,by_file = self.order,self.by_file
        for pos,path in enumerate(paths):
            old = by_file.get(path)
            lo = 0
            if old is None:
                score = weight
            else:
                lo = bisect_left(ordered,old)
                ordered.pop(lo)
                score = old[0]+weight
            row = (score,self.end-pos,path)
            by_file[path] = row
            if lo == len(ordered) or row > ordered[-1]:
                ordered.append(row)
            else:
                insort_right(ordered,row,lo)
        if len(ordered)>=3:
            return ordered[-1][2],ordered[-2][2],ordered[-3][2]
        return tuple(row[2] for row in reversed(ordered))


class IndexedHeap:
    def __init__(self,meter=None):
        self.heap = []
        self.location = {}
        self.end = 0

    def step(self,paths):
        weight = Fraction(1,len(paths))
        self.end += len(paths)
        heap,location = self.heap,self.location
        for pos,path in enumerate(paths):
            slot = location.get(path)
            if slot is None:
                row = (weight,self.end-pos,path)
                slot = len(heap)
                heap.append(row)
            else:
                row = (heap[slot][0]+weight,self.end-pos,path)
            while slot:
                parent = (slot-1)//2
                above = heap[parent]
                if above >= row:
                    break
                heap[slot] = above
                location[above[2]] = slot
                slot = parent
            heap[slot] = row
            location[path] = slot
        n = len(heap)
        if n<3:
            return (heap[0][2],) if n==1 else (heap[0][2],heap[1][2])
        winner,other = (1,2) if heap[1]>heap[2] else (2,1)
        third = heap[other]
        left = 2*winner+1
        if left<n and heap[left]>third:
            third = heap[left]
        if left+1<n and heap[left+1]>third:
            third = heap[left+1]
        return heap[0][2],heap[winner][2],third[2]
