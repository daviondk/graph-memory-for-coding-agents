"""Maintain the exact ordered top three under positive score updates, using two number representations."""
from fractions import Fraction
from math import lcm


SCALE = lcm(*range(1,17))
BOTTOM = (0,0,-1)


def fraction_weight(width):
    return Fraction(1,width)


def scaled_weight(width):
    if SCALE % width == 0:
        return SCALE // width
    return Fraction(SCALE,width)


class HeapFraction:
    weight = staticmethod(fraction_weight)

    def __init__(self,meter=None):
        self.heap = []
        self.location = {}
        self.end = 0

    def step(self,paths):
        weight = self.weight(len(paths))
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


class HeapInt(HeapFraction):
    weight = staticmethod(scaled_weight)


class TinyFraction:
    weight = staticmethod(fraction_weight)

    def __init__(self,meter=None):
        self.rows = {}
        self.winners = (BOTTOM,BOTTOM,BOTTOM)
        self.end = 0

    def step(self,paths):
        weight = self.weight(len(paths))
        self.end += len(paths)
        rows = self.rows
        first,second,third = self.winners
        for pos,path in enumerate(paths):
            old = rows.get(path)
            key = (old[0]+weight if old is not None else weight,self.end-pos,path)
            rows[path] = key
            if key<=third:
                continue
            if key>first:
                # If an incumbent moves up, only the winners it overtakes move down.
                if old is not first:
                    if old is not second:
                        third = second
                    second = first
                first = key
            elif key>second:
                if old is not second:
                    third = second
                second = key
            else:
                third = key
        self.winners = first,second,third
        if third is not BOTTOM:
            return first[2],second[2],third[2]
        return (first[2],) if second is BOTTOM else (first[2],second[2])


class TinyInt(TinyFraction):
    weight = staticmethod(scaled_weight)
